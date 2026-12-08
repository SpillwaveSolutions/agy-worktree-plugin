# Antigravity worker plugin (agy-worktree)

Hand a well-scoped coding task from Claude Code, Codex, or Grok Build to a headless Google Antigravity worker. The worker runs `agy -p` with no permission prompts inside an isolated Lima VM. You get back a patch to review, and the work uses your Google AI plan quota.

| | |
|---|---|
| **Version** | 0.1.0 |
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

Each job starts and ends by stopping every worker process. The worker cannot use `cron` or `at`, and it cannot change the `agy` binary (root owns `/usr/local/bin/agy`). Run one job at a time.

### Residual risk

`agy` needs `www.googleapis.com` (it calls `oauth2/v2/userinfo`). The same host serves Google upload APIs, such as Cloud Storage and Drive. An HTTPS proxy cannot filter by path, so a worker that follows hostile instructions in a repo could upload that job's source to a Google account it holds a token for. Delegate only code that you would be willing to show Google, and never put secrets in a delegated repo.

## Install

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

Run this once per Mac.

1. Create the VM and install `agy`:

   ```bash
   agy-sandbox setup
   ```

2. Sign in to Google. Pick **Google OAuth**, not **Use a Google Cloud project**. Open the printed URL, sign in, and paste the code back. Type `/quit` when done.

   ```bash
   agy-sandbox signin
   ```

3. Check the isolation. The first line must say `reachable`, and every check line must say `DENIED` or `ABSENT`:

   ```bash
   agy-sandbox probe
   ```

## Delegate a task

In any host, ask the agent to use the `agy-task` skill. From a shell:

```bash
agy-delegate <repo-dir> "<task>" [--model M] [--timeout SECONDS] [--base REV]
```

| Setting | Default | Purpose |
|---|---|---|
| `AGY_VM` | `agy-sandbox` | Lima VM name |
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
