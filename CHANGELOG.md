# Changelog

## 0.2.0

- VM pool: `agy-delegate` leases the first free, signed-in VM from `AGY_VMS`, so jobs run in parallel. The default pool has three names. `AGY_VM` pins one VM, and `AGY_POOL_WAIT` limits the wait.
- One lease per VM replaces the global lock. Cleanup stops only the worker processes in the leased VM.
- `agy-sandbox` commands take a VM name. New commands: `pool add` and `pool status`.
- `run.json` and the final JSON line name the VM.
- `AGY_BACKEND` seam: every VM operation goes through `scripts/lib/backend-lima.sh`. `lima` is the only supported value.
- `probe` checks that the worker cannot reach another pool VM, directly or through the proxy.

## 0.1.0

- `agy-task` skill for Claude Code, Codex, and Grok Build.
- `agy-delegate`: send a `git archive` of a pinned commit to the VM, run `agy -p` with no prompts, return a patch.
- `agy-sandbox`: set up, sign in, probe, update, and delete the Lima VM.
- VM isolation: no host mounts or forwarding, unprivileged worker, Google-only egress through a local proxy, rules reapplied on every boot.
