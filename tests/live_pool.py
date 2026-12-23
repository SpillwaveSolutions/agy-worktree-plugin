#!/usr/bin/env python3
"""Run two synthetic delegations through two provisioned Lima workers.

Usage: python3 tests/live_pool.py VM1 VM2
Uses the normal driver, locks, VM lifecycle, clean git archives and collection.
Only the model call and the provider quota check are replaced. Each guest
process blocks until both checkouts exist and independently verifies its
sibling's marker is absent. No model, sign-in, or real repo is used.
"""

import concurrent.futures
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
WORKER = """set -eu
cd "jobs/$1"
touch fixture-ready
for _ in $(seq 1 120); do
    test ! -e fixture-ready && break
    sleep 1
done
test ! -e fixture-ready
peer="marker-$2"
for file in ../*/"$peer"; do
    if test -e "$file"; then echo 'peer marker visible' >&2; exit 1; fi
done
cat marker-* > result.txt
printf '{"synthetic":true}\\n'
"""

# Limit the substitution to the provider's two invocations. All filesystem
# transfers, guest setup, git operations and worker termination run in Lima.
TRANSPORT = '''#!/usr/bin/env python3
import os, re, sys
args = sys.argv[1:]
if len(args) >= 3 and args[0] == "shell":
    vm = args[1]
    if args[2:] == ["w-run", "agy", "usage"]: sys.exit(0)
    if args[2:5] == ["w-run", "bash", "-c"] and " agy -p " in args[-1]:
        job = re.match(r"cd ~/jobs/([a-zA-Z0-9-]+) && timeout ", args[-1]).group(1)
        peer = "b" if vm == os.environ["SMOKE_FIRST"] else "a"
        args[2:] = ["w-run", "bash", "-c", os.environ["SMOKE_WORKER"], "_", job, peer]
os.execv(os.environ["SMOKE_LIMA"], [os.environ["SMOKE_LIMA"], *args])
'''


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def main(a, b):
    if a == b or not all(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]*", v) for v in (a, b)):
        sys.exit("Provide two distinct Lima instance names")
    lima = shutil.which("limactl")
    if not lima:
        sys.exit("Install Lima to run the live pool test")
    for vm in (a, b):
        status = subprocess.run([lima, "list", "--format", "{{.Status}}", vm],
                                capture_output=True, text=True)
        if status.returncode or status.stdout.strip() != "Running":
            sys.exit(f"Start and provision {vm} before running this test")

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        # Keep the driver's actual per-VM locks so another job cannot be interrupted.
        bin_dir = home / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "limactl"
        shim.write_text(TRANSPORT)
        shim.chmod(0o755)
        env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", SMOKE_LIMA=lima,
                   SMOKE_WORKER=WORKER, SMOKE_FIRST=a, AGY_VMS=f"{a},{b}", AGY_POOL_WAIT="0")
        repo = home / "synthetic"
        subprocess.run(["git", "init", "-q", repo], check=True)
        token = uuid.uuid4().hex
        (repo / ("token-" + token)).touch()
        revisions = []
        for marker in ("a", "b"):
            if marker == "b":
                (repo / "marker-a").unlink()
            (repo / ("marker-" + marker)).write_text(marker + "\n")
            git(repo, "add", "-A")
            git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@invalid",
                "commit", "-qm", "synthetic fixture " + marker)
            revisions.append(git(repo, "rev-parse", "HEAD"))

        def job(vm, revision):
            return subprocess.run([ROOT / "scripts/agy-delegate", repo, "Synthetic fixture",
                                   "--base", revision], env=dict(env, AGY_VM=vm),
                                  capture_output=True, text=True, timeout=240)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(job, vm, rev) for vm, rev in zip((a, b), revisions)]
            # Identify only checkouts from this test. Never touch another worker's files.
            pending = {a: "a", b: "b"}
            gates = {}
            deadline = time.monotonic() + 90
            while pending and time.monotonic() < deadline and not any(f.done() for f in futures):
                for vm, marker in list(pending.items()):
                    lease = Path.home() / ".agy-delegate/locks" / vm
                    if not lease.exists():
                        continue
                    ident = lease.read_text().strip()
                    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{32}", ident):
                        continue
                    directory = f"/home/worker/jobs/{ident}"
                    check = f"test -f {directory}/fixture-ready && test -f {directory}/marker-{marker} && test -f {directory}/token-{token}"
                    rc = subprocess.run([lima, "shell", vm, "w-run", "bash", "-c", check],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if not rc.returncode:
                        gates[vm] = directory + "/fixture-ready"
                        del pending[vm]
                if pending:
                    time.sleep(.3)
            if pending:
                for f in futures:
                    if f.done():
                        result = f.result()
                        print(result.stdout, result.stderr, file=sys.stderr)
                raise RuntimeError("Both synthetic checkouts did not overlap")
            for vm, gate in gates.items():
                subprocess.run([lima, "shell", vm, "w-run", "rm", gate], check=True)
            for marker, vm, f in zip(("a", "b"), (a, b), futures):
                result = f.result()
                if result.returncode:
                    raise RuntimeError(result.stderr + result.stdout)
                receipt = json.loads(result.stdout.splitlines()[-1])
                assert receipt["vm"] == vm and receipt["exit"] == 0
                assert json.loads(Path(receipt["run"]).read_text()) == {"synthetic": True, "vm": vm}
                patch = Path(receipt["patch"]).read_text()
                assert "diff --git a/result.txt b/result.txt" in patch and "\n+" + marker + "\n" in patch
                print(f"{vm}: {receipt['job']} returned its own patch")
        output = subprocess.check_output([ROOT / "scripts/agy-sandbox", "pool", "status"],
                                         env=env, text=True)
        assert sum(row.endswith("\tfree") for row in output.splitlines()) == 2, output
        print("Both leases released")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
