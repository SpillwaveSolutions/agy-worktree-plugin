# Antigravity worker plugin (agy-worktree)

Hand a well-scoped coding task from Claude Code, Codex, or Grok Build to a headless Google Antigravity worker. The worker runs `agy -p` with no permission prompts inside an isolated Lima VM. You get back a patch to review, and the work uses your Google AI plan quota.

| | |
|---|---|
| **Version** | 0.2.0 |
| **Hosts** | Claude Code, Codex, Grok Build |
| **Needs** | macOS with [Lima](https://lima-vm.io) (`brew install lima`), a personal Google AI plan |
| **Origin** | Planning board #345, pilot #362 |

## How it works

1. The driver (Claude Code, Codex, or Grok) runs `agy-delegate <repo> "<task>"`.
2. `agy-delegate` exports the committed tree with `git archive` and copies it into the VM. The worker never sees `.git`, uncommitted work, or any host folder.
3. The worker runs `agy -p ... --dangerously-skip-permissions` as an unprivileged user in the VM.
4. `agy-delegate` returns `~/.agy-delegate/jobs/<id>/patch.diff` and deletes the job from the VM. It never writes to your repo.
5. The driver reviews the patch, applies it, and runs the tests itself.

## Isolation

The VM is the boundary. Antigravity's own permission system is not.

- No host mounts, no SSH agent or X11 forwarding, no host SSH keys, and no port forwards.
- The worker user has no `sudo` and holds no host credentials.
- `iptables` lets the worker reach only a local `tinyproxy`. The proxy allows only the Google API hosts that `agy` uses. Direct traffic, DNS, IPv6, the host, and the LAN are rejected.
- The provision script runs on every boot, so the rules come back after a restart.
- The Google login lives in a throwaway keyring inside the VM. `agy-sandbox destroy` deletes it.

`agy-sandbox probe` checks all of this from inside the VM. It also checks that the admin user can reach the internet, so a `DENIED` line proves the firewall works and not that the network is down.

Each job starts and ends by stopping the worker processes in its leased VM. The worker cannot use `cron` or `at`, and it cannot change the `agy` binary (root owns `/usr/local/bin/agy`). Different VMs can run jobs concurrently.

### Residual risk

`agy` needs `www.googleapis.com` (it calls `oauth2/v2/userinfo`). The same host serves Google upload APIs, such as Cloud Storage and Drive. An HTTPS proxy cannot filter by path, so a worker that follows hostile instructions in a repo could upload that job's source to a Google account it holds a token for. Delegate only code that you would be willing to show Google, and never put secrets in a delegated repo.

## Install

The install commands pin `v0.1.0`, because no `v0.2.0` tag exists yet. Version 0.1.0 has no VM pool. The release of 0.2.0 must update these pins.

### Claude Code

```bash
claude plugin marketplace add "https://github.com/SpillwaveSolutions/agy-worktree-plugin.git#v0.1.0"
claude plugin install agy-worktree@agy-worktree-marketplace --scope user
```

On Claude Code 2.1.337, `claude plugin list --json` shows `agy-worktree@agy-worktree-marketplace` enabled at version `0.1.0` with scope `user`.

### Grok Build

```bash
grok plugin install SpillwaveSolutions/agy-worktree-plugin@v0.1.0
```

Grok Build reads `.claude-plugin/` with no extra setup. `.grok-plugin/marketplace.json` is an optional native pin.

### Codex

```bash
codex plugin marketplace add SpillwaveSolutions/agy-worktree-plugin --ref v0.1.0
codex plugin add agy-worktree@agy-worktree-marketplace
```

On Codex CLI 0.174.0, `codex plugin list --marketplace agy-worktree-marketplace --json` shows `agy-worktree` installed and enabled at version `0.1.0`.

### Command line (any host)

Link the two scripts onto your `PATH`:

```bash
ln -sf "$PWD/scripts/agy-delegate" "$PWD/scripts/agy-sandbox" ~/.local/bin/
```

## Set up the sandbox

Run these steps for the first VM on each Mac. The host scripts require Python 3, Bash, Git and Lima.

1. Create the VM and install `agy`:

   ```bash
   agy-sandbox setup
   ```

2. Sign in to Google. Pick **Google OAuth**, not **Use a Google Cloud project**. Open the printed URL, sign in, and paste the code back. Type `/quit` when done.

   ```bash
   agy-sandbox signin
   ```

3. Check the isolation. Each `CONTROL` line must say `reachable` or print an HTTP code. Every check line must say `DENIED` or `ABSENT`:

   ```bash
   agy-sandbox probe
   ```

### Run parallel jobs

The default pool contains three names: `agy-sandbox`, `agy-sandbox-2` and `agy-sandbox-3`. The driver uses provisioned members in order. To add a second member, create it from the sandbox template, sign in interactively with Google OAuth, and run the isolation probe on both VMs.

```bash
agy-sandbox pool add agy-sandbox-2
agy-sandbox signin agy-sandbox-2
agy-sandbox probe agy-sandbox
agy-sandbox probe agy-sandbox-2
agy-sandbox pool status
```

Each running VM uses 2 CPUs and 4 GiB of RAM and has a 20 GiB virtual disk. Three running VMs use 12 GiB of RAM. Each VM needs its own human sign-in. All workers share the same Google AI plan quota. Use fresh VMs so credentials stay in the instance where you signed in.

`pool status` lists the Lima state, sign-in check, last probe result and current lease. A busy VM shows its job ID, and its sign-in state comes from the check at the start of that job. The driver checks sign-in with `agy usage` before a delegation. Per-VM operating-system locks release when their holders exit. Empty or stale metadata files in `~/.agy-delegate/locks` can stay in place. Finish jobs started with version 0.1.0 before switching every driver to the pool scripts. Older drivers use a separate global lock.

All lifecycle commands accept a VM name. For example, `agy-sandbox usage agy-sandbox-2` queries the plan from the second worker. The probe also checks that the worker cannot reach the SSH server of each other running pool VM, directly or through the proxy. The admin user makes the same connection first, so a `DENIED` line proves the firewall works. An `ABSENT` line names a pool VM that does not exist. A `SKIPPED` line names a pool VM that exists but does not run. The probe then records `not proven` and exits with code 1. Start that VM and run the probe again. A new pool VM clears all earlier probe results. The final job receipt and `run.json` identify the selected VM. The original worker output is in `worker-output.json` alongside the patch.

## Delegate a task

In any host, ask the agent to use the `agy-task` skill. From a shell:

```bash
agy-delegate <repo-dir> "<task>" [--model M] [--timeout SECONDS] [--base REV]
```

| Setting | Default | Purpose |
|---|---|---|
| `AGY_VM` | unset | Pin a delegation to one VM |
| `AGY_VMS` | `agy-sandbox,agy-sandbox-2,agy-sandbox-3` | Ordered, comma-separated pool |
| `AGY_BACKEND` | `lima` | VM backend. `lima` is the only supported value. The scripts refuse any other value. |
| `AGY_POOL_WAIT` | `600` | Seconds to wait for a busy member. Set to zero for an immediate result. |
| `AGY_MODEL` | `gemini-4-neon-medium` | Model for the worker |
| `AGY_TIMEOUT` | `1200` | Seconds before the run stops |

## Changes from the PRD

[PRD.md](PRD.md) proposed a host git worktree with an agy path-deny list. The #345 pilot used a VM instead, because a worktree gives rollback, not isolation, and a deny list inside agy is not a boundary that you can enforce from outside. The plugin returns a patch for the driver to review. It does not open pull requests or fast-forward branches by itself.

## Terms

The plugin runs the unmodified `agy` CLI in headless mode, signed in by you through Google's own sign-in flow. It never extracts, copies, or proxies your Google credentials. See [references/terms-notes.md](references/terms-notes.md).

## Development

```bash
python3 tools/check_consistency.py
python3 -m unittest discover -s tests -v
```

CI runs these checks with a fake `limactl`. CI has no macOS host for two real VMs, so run the next test by hand before each release and record the result in the pull request.

With two idle, provisioned VMs running, the following integration test sends separate commits of a temporary fixture repo through the real Lima driver. It substitutes a deterministic worker for the model call. It checks that the two jobs overlap, each patch contains its own marker, each guest cannot see the other checkout, and both leases release. It uses no Google quota.

```bash
python3 tests/live_pool.py agy-sandbox agy-sandbox-2
```

Every VM operation goes through the functions in `scripts/lib/backend-lima.sh`. To add a backend, write `scripts/lib/backend-<name>.sh` with the same functions and add the name to `BACKENDS` in `scripts/lib/vm-pool.py`.
