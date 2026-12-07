# Changelog

## 0.1.0

- `agy-task` skill for Claude Code, Codex, and Grok Build.
- `agy-delegate`: send a `git archive` of a pinned commit to the VM, run `agy -p` with no prompts, return a patch.
- `agy-sandbox`: set up, sign in, probe, update, and delete the Lima VM.
- VM isolation: no host mounts or forwarding, unprivileged worker, Google-only egress through a local proxy, rules reapplied on every boot.
