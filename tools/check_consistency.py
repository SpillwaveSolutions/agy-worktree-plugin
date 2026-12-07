#!/usr/bin/env python3
"""Packaging guard: one version everywhere, and every skill linked into every host's skills folder."""

from __future__ import annotations

import glob
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST_SKILL_DIRS = (".agents/skills", ".claude/skills", ".grok/skills")


def main() -> int:
    errors: list[str] = []
    expected = json.load(open(os.path.join(REPO, "plugin.json")))["version"]
    files = sorted(glob.glob(os.path.join(REPO, ".*-plugin", "*.json")) + glob.glob(os.path.join(REPO, ".agents", "plugins", "*.json")))
    for path in files:
        data = json.load(open(path))
        values = [data.get("version")] + [p.get("version") for p in data.get("plugins") or []]
        for value in values:
            if isinstance(value, str) and value != expected:
                errors.append(f"{os.path.relpath(path, REPO)}: version {value} != {expected}")
    m = re.search(r"^\|\s*\*\*Version\*\*\s*\|\s*([^|\s]+)\s*\|", open(os.path.join(REPO, "README.md")).read(), re.M)
    if not m or m.group(1) != expected:
        errors.append(f"README.md: | **Version** | row missing or != {expected}")
    skills = sorted(d for d in os.listdir(os.path.join(REPO, "skills")) if os.path.isfile(os.path.join(REPO, "skills", d, "SKILL.md")))
    for host in HOST_SKILL_DIRS:
        for skill in skills:
            link = os.path.join(REPO, host, skill)
            if not (os.path.islink(link) and os.path.isfile(os.path.join(link, "SKILL.md"))):
                errors.append(f"{host}/{skill}: missing or broken symlink to skills/{skill}")
    print(f"agy-worktree consistency: {len(files) + 1} manifests at {expected}, {len(skills)} skills x {len(HOST_SKILL_DIRS)} hosts")
    for e in errors:
        print(f"  FAIL {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
