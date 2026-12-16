# Design: parallel Antigravity workers and the choice of sandbox (board #474)

| | |
|---|---|
| **Ticket** | [planning-board #474](https://github.com/SpillwaveSolutions/planning-board/issues/474) |
| **Status** | Proposal for Rick's decision. Nothing here is built yet. |
| **Applies to** | agy-worktree 0.1.0 (`scripts/agy-delegate`, `scripts/agy-sandbox`, `vm/agy-sandbox.yaml`) |
| **Prior work** | [#345](https://github.com/SpillwaveSolutions/planning-board/issues/345) idea and plugin, [#362](https://github.com/SpillwaveSolutions/planning-board/issues/362) MacBook pilot, [#437](https://github.com/SpillwaveSolutions/planning-board/issues/437) universal plugin platform |

## Summary

- Keep a Lima VM as the boundary for the Antigravity worker, and run a pool of them so two or more jobs run at once.
- Put the VM behind a small backend seam, so Apple `container` or Docker Sandboxes can be added later without changing the skill or the drivers.
- Use each driver's own built-in sandbox (Claude Code `/sandbox`, Codex, Grok Build) for the driver, not for the worker. The two layers do different jobs.
- Fix one small isolation gap on the way: check that one pool VM cannot reach another.

## The question Rick asked: is Lima the only sandbox we should use?

No single tool covers both halves of the problem, so the answer is "Lima for the worker, the host's own sandbox for the driver, and a seam for later backends."

There are two different things to contain:

1. **The worker.** `agy -p --dangerously-skip-permissions` reads a repo and follows whatever it says, with no prompts. Repo text, an issue, or a log can carry instructions nobody gave it. Treat it as untrusted code. Anthropic's own guidance for that case is a separate container or VM, not Bash sandboxing ([sandboxing overview](https://code.claude.com/docs/en/sandboxing): "Bash sandboxing isn't a security boundary").
2. **The driver.** Claude Code, Codex, or Grok Build runs `agy-delegate`, reads the patch, applies it on the host, and runs the tests. Its risk is the ordinary one in Rick's article: approval fatigue and a test script that writes or connects somewhere it shouldn't. The host's OS sandbox is the right tool here.

### Options for the worker boundary

| Option | Boundary | Fits a Mac today | Egress control | Cost per worker | Verdict |
|---|---|---|---|---|---|
| **Lima VM (current)** | Full VM (Apple Virtualization, `vmType: vz`), own kernel | Yes, any Apple silicon or Intel Mac with Lima | Ours: `iptables` owner match to a local `tinyproxy` with a Google-only allowlist. Proven by `agy-sandbox probe` | 2 CPUs, 4 GiB RAM, 20 GiB disk today; one Google sign-in | **Keep. Default and only backend for the pool.** |
| One VM, several worker users | Shared kernel and VM; separate UIDs | Yes | Same proxy, per-UID rules | Less RAM; still one sign-in per user keyring | Reject. Jobs share `/tmp`, the proxy and the kernel. The ticket asks for per-job isolation. |
| Claude Code sandbox or Anthropic `sandbox-runtime` (Seatbelt / bubblewrap) around `agy` on the host | Same kernel and user as Rick; restricts writes and network | Yes | Hostname proxy | Nearly free | Reject for the worker. Reads most of the home folder by default, the macOS Keychain is not covered, and Anthropic says not to rely on it for hostile code. Good for the driver. |
| Grok Build `--sandbox strict` | Seatbelt on macOS, Landlock on Linux | Yes | Child network blocking is a no-op on macOS per the [Grok sandbox docs](https://docs.grok.com/build/features/sandbox) | Free | Driver only, and weaker on macOS than Claude Code's. |
| **Apple `container`** | One lightweight VM per container | Only on macOS 26 and Apple silicon | None built in; we would ship the same proxy in the image | Lower than a full Lima VM; fast start | **Candidate second backend.** Revisit when every Mac that runs the pool is on macOS 26. Needs a persistent credential volume per worker and our own egress rules. |
| **Docker Sandboxes (`sbx`)** | One microVM per sandbox, own kernel | Yes (Hypervisor.framework) | Policy set by infrastructure; credentials injected outside the VM. Org-wide policy is an enterprise feature | Lower than a full VM | Candidate. The supported agent list does not name Antigravity, so a custom agent is unverified. Watch, do not adopt yet. |
| Firecracker or other microVMs | MicroVM, own kernel | No. Needs Linux KVM | Ours | Very low | Fits a future Linux host (the designated Linux host in board `AGENTS.md`) or a cloud runner, not Rick's Mac. Out of scope for #474. |
| Claude Code on the web / cloud sessions | Anthropic-managed container, Git proxy holds the token | N/A | Environment allowlist | No local RAM | Wrong place for `agy`: it would put Rick's personal Google sign-in in a cloud session. Right place for Claude-only work, and the model for credential handling (see below). |

### Why Lima stays the default

- It is the only option already proven against this exact worker: the #362 pilot and the 0.1.0 probe show 22 checks denied, a live task passing, and egress rules surviving a reboot.
- It runs on every Mac Rick uses today. Apple `container` needs macOS 26.
- Lima 2.x adds features that help a pool: `limactl clone` to copy a provisioned VM, `limactl start --mount-none`, and `limactl shell --sync` for reviewing changes before they reach the host ([Lima 2.1 post](https://www.cncf.io/blog/2026/03/25/lima-v2-1-macos-guests-and-enhanced-ai-agent-safety/), [`limactl clone`](https://lima-vm.io/docs/reference/limactl_clone/)). We do not need `--sync`, because `agy-delegate` already returns a patch, but it confirms the direction.

## Pool design (the #474 build)

### Configuration

- `AGY_VMS` names the pool, for example `agy-sandbox,agy-sandbox-2,agy-sandbox-3`. Default: `agy-sandbox` only, so 0.1.0 behavior is unchanged until a person adds VMs.
- `AGY_VM` still pins one VM and skips pool selection.
- `AGY_POOL_WAIT` (seconds, default 600) is how long `agy-delegate` waits for a free VM before it exits with a clear message.
- A backend seam: `AGY_BACKEND=lima` is the only value in this release. Every VM operation (`list`, `start`, `copy-in`, `exec-as-worker`, `exec-as-root`, `stop-worker`) goes through one small function set in a shared `scripts/lib/backend-lima.sh`, so a later Apple `container` or Docker Sandboxes backend is one new file.

### Locks

- One lock per VM: `~/.agy-delegate/locks/<vm>/`, made with an atomic `mkdir`.
- The lock holds `pid`, `job`, and `started` files. A lock whose `pid` no longer runs (`kill -0` fails) and that is older than `AGY_TIMEOUT` plus a margin is stale. `agy-delegate` reports it and takes it over only then. It never deletes a live lock.
- Selection walks `AGY_VMS` in order and takes the first VM whose lock it can create and that is signed in. A VM that is not running is started first.

### Cleanup stays per VM

The current `pkill -KILL -u worker` already runs inside one VM, so it cannot reach another VM's worker. The change is only that it now runs against the selected VM, and the global lock goes away. The design keeps the rule from 0.1.0: each job starts and ends by stopping every worker process in its own VM.

### `agy-sandbox` takes a VM name

- `agy-sandbox <command> [vm]` for `setup`, `signin`, `probe`, `status`, `usage`, `update`, `destroy`. Without a name it uses `AGY_VM` or `agy-sandbox`, as today.
- `agy-sandbox pool add <name>` creates a new VM from `vm/agy-sandbox.yaml` (or clones a stopped, never signed-in template with `limactl clone`, which is faster), installs `agy`, and prints the sign-in step for a person.
- `agy-sandbox pool status` prints one line per pool VM: state, sign-in state, last probe result, and busy or free (with the job id when busy).

### Sign-in

Each VM needs its own Google OAuth sign-in by a person, as the ticket says. Do not clone a VM after it is signed in. Cloning copies the Google token, which breaks the plugin's rule that it never copies credentials ([terms notes](../../references/terms-notes.md)). Clone only an unsigned template.

### Isolation checks for every VM

- `probe` runs on each pool VM and must pass on each.
- New probe line: the worker in one VM cannot reach another pool VM. Lima's default user-mode network should already keep VMs apart; the probe proves it instead of assuming it.
- Receipts: `run.json` and the final JSON line both name the VM, so every patch says where it came from.

### Quota and Mac cost

All pool VMs draw on the same Google AI plan. Three parallel jobs use the five-hour quota about three times as fast. `pool status` shows `agy usage` for one VM as the plan's remaining quota. Each VM costs 2 CPUs and 4 GiB of RAM while running; three VMs take 12 GiB. The README states both.

### Test

A test runs two delegations at once on two VMs against a synthetic repo. It shows that both patches return, both locks clear, each receipt names a different VM, and neither job saw the other job's files. A unit test covers stale-lock detection with a fake `limactl` on `PATH`, so CI does not need a VM.

## Driver side: use each host's built-in sandbox

This is where Rick's article applies directly. The driver runs ordinary build and test commands on the host, and approval fatigue is the risk.

- **Claude Code.** Manual mode with `/sandbox` auto-allow, `allowUnsandboxedCommands: false`, `failIfUnavailable: true`, and a `strictAllowlist` of the package registries the project needs, set in `~/.claude/settings.json` or passed with `--settings` (Claude Code ignores `strictAllowlist` in repo settings). `agy-delegate` itself needs to write `~/.agy-delegate` and talk to Lima under `~/.lima`. The pool test must find the smallest `allowWrite` and socket settings that let it run inside the sandbox, so it does not need an `excludedCommands` entry or an unsandboxed retry. The README will publish that snippet.
- **Codex.** `codex exec -s workspace-write` already worked in the 0.1.0 live test. Record which writes outside the workspace `agy-delegate` needs, as above.
- **Grok Build.** Use `--sandbox workspace` or a custom profile in `~/.grok/sandbox.toml`. Its child-network blocking does not apply on macOS, so do not count on it for egress.

The universal plugin goal (#437) fits this split: the worker boundary lives in the plugin and is the same for all three hosts; the driver policy is a per-host settings snippet in the README.

## Credentials: follow the Git-proxy pattern where we can

Anthropic's cloud sessions keep the GitHub token in a proxy outside the agent. The plugin already follows that pattern for the parts it controls: the worker has no GitHub, AWS, SSH, Claude, or Codex credentials, and the driver alone applies, commits, and pushes. The Google token must stay in the VM, because `agy` holds it itself.

The known residual risk from 0.1.0 remains: `www.googleapis.com` also serves upload APIs, and a hostname proxy cannot filter by path. A later hardening ticket could make the in-VM proxy terminate TLS with a root-owned CA and allow only the paths `agy` uses. This hardening is out of scope for #474 and needs its own review, because it changes the trust boundary.

## Out of scope for #474

- Apple `container` and Docker Sandboxes backends (seam only).
- Linux host or cloud pools (Firecracker).
- Path-level filtering of `www.googleapis.com`.
- Automatic pull requests from worker patches.

## Open decisions for Rick

1. Backend scope: Lima-only pool with a backend seam (recommended), or build a second backend now.
2. Default pool size when a person runs `pool add`: 3 (Simon's proposal, matches the three-subagent limit, 12 GiB RAM while running) or 2.
3. Whether to mark #474 Ready once the design is accepted.
