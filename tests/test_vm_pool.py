"""Exercise both normal entry points with two isolated temporary Lima fixtures."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
DELEGATE = ROOT / "scripts/agy-delegate"
SANDBOX = ROOT / "scripts/agy-sandbox"

# Each VM has an independent worker home. Collection uses git against the real
# exported base so an empty or incorrectly attributed patch fails the test.
FAKE_LIMA = '''#!/usr/bin/env python3
import os, pathlib, shutil, subprocess, sys, tarfile, time
root = pathlib.Path(os.environ["FIXTURE"])
args = sys.argv[1:]
op = args.pop(0)
# No Lima process may inherit the VM lease.
try: os.fstat(9)
except OSError: pass
else: (root / "leaked").write_text(op)
if op == "list":
    vm = args[-1]
    if vm not in ("alpha", "beta"): sys.exit(1)
    if "SSHLocalPort" in args[1]: print(60022); sys.exit()
    print("Stopped" if (root / vm / "stopped").exists() else "Running"); sys.exit()
if op == "start":
    if (root / args[-1] / "broken").exists(): sys.exit("level=fatal msg=\\"no disk space\\"")
    # Like the real limactl, leave a background host agent that keeps inherited descriptors.
    (root / args[-1] / "stopped").unlink()
    agent = subprocess.Popen(["sleep", "30"], close_fds=False, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (root / "agent").write_text(str(agent.pid)); sys.exit()
if op == "copy":
    src, dst = args
    vm, path = dst.split(":", 1)
    shutil.copy(src, root / vm / pathlib.Path(path).name); sys.exit()
assert op == "shell", args
vm = args.pop(0)
guest = root / vm
def git(*cmd): return subprocess.run(["git", "-C", str(job), *cmd], check=True)
if args[:2] == ["sudo", "pkill"]: sys.exit()
# The isolation probe: the admin user reaches everything, the worker reaches only the proxy.
if args[0] == "curl": sys.exit()
if args[0] == "getent": print("192.168.7.2 STREAM host.lima.internal"); sys.exit()
if "python3" in args: sys.exit(int(args[0] == "w-run"))
if args[:3] == ["w-run", "bash", "-s"]:
    print("DENIED   host gateway " + args[3])
    print("CONTROL  www.googleapis.com via proxy: HTTP 404"); sys.exit()
if args[:3] == ["sudo", "bash", "-s"]:
    ident = args[-1]
    job = guest / ident
    job.mkdir()
    with tarfile.open(guest / (ident + ".tar")) as tar:
        tar.extractall(job)
    (guest / "active").write_text(ident)
    sys.exit()
if args[:3] == ["sudo", "bash", "-c"]:
    active = guest / "active"
    if active.exists():
        shutil.rmtree(guest / active.read_text()); active.unlink()
    sys.exit()
if args[0:2] == ["sudo", "chown"]: sys.exit()
if args[:3] == ["w-run", "agy", "--version"]: print("fake"); sys.exit()
if args[:3] == ["w-run", "agy", "usage"]:
    if (guest / "slow").exists():
        (guest / "slow").rename(guest / "checking")
        while not (guest / "finish").exists(): time.sleep(.05)
    sys.exit(int((guest / "unsigned").exists()))
job = guest / (guest / "active").read_text()
if args[:2] == ["w-run", "git"]: git("rev-parse", "HEAD"); sys.exit()
assert args[:3] == ["w-run", "bash", "-c"], args
cmd = args[-1]
if "git init" in cmd:
    git("init", "-q"); git("add", "-A"); git("-c", "user.name=test", "-c", "user.email=test@invalid", "commit", "-qm", "base")
elif "timeout" in cmd:
    marker = (job / "marker").read_text()
    (guest / "running").touch()
    for _ in range(200):
        if (guest / "finish").exists(): break
        time.sleep(0.05)
    else: sys.exit(99)
    assert len(list(guest.glob("*/marker"))) == 1
    (job / "output").write_text(marker)
    print('{"ok": true}')
elif "git diff" in cmd:
    git("add", "-A")
    git("diff", "--cached", "--stat" if "--stat" in cmd else "--binary", cmd.split()[-1])
else: raise ValueError(cmd)
'''


class Pool(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(os.environ, HOME=temp.name, FIXTURE=temp.name,
                        PATH=temp.name + ":" + os.environ["PATH"],
                        AGY_VMS="alpha,beta", AGY_POOL_WAIT="0")
        self.env.pop("AGY_VM", None)
        path = self.root / "limactl"
        path.write_text(FAKE_LIMA)
        path.chmod(0o755)
        for vm in ("alpha", "beta"):
            (self.root / vm).mkdir()
        self.addCleanup(lambda: self.assertFalse((self.root / "leaked").exists(), "limactl inherited the lease"))
        self.repo = self.root / "repo"
        subprocess.run(["git", "init", "-q", self.repo], check=True)

    def commit(self, value):
        (self.repo / "marker").write_text(value)
        def git(*args):
            return subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()
        git("add", "marker")
        git("-c", "user.name=test", "-c", "user.email=test@invalid", "commit", "-qm", value)
        return git("rev-parse", "HEAD")

    def start(self, rev, **env):
        proc = subprocess.Popen([DELEGATE, self.repo, "copy marker to output", "--base", rev],
                                env=dict(self.env, **env), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, proc)
        return proc

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()
        proc.communicate()

    def running(self, vm, proc):
        for _ in range(200):
            if (self.root / vm / "running").exists():
                return
            if proc.poll() is not None:
                self.fail(proc.communicate())
            time.sleep(.05)
        self.fail("worker did not start: " + vm)

    def status(self):
        return subprocess.check_output([SANDBOX, "pool", "status"], env=self.env, text=True)

    def test_parallel_delegates_and_exclusive_maintenance(self):
        first = self.start(self.commit("one"))
        self.running("alpha", first)
        second = self.start(self.commit("two"))
        self.running("beta", second)
        self.assertEqual(self.status().count("signed in (at job start)"), 2)
        self.assertEqual(self.status().count("busy "), 2)
        self.assertEqual([p.read_text() for p in (self.root / "alpha").glob("*/marker")], ["one"])
        self.assertEqual([p.read_text() for p in (self.root / "beta").glob("*/marker")], ["two"])
        for command in ([DELEGATE, self.repo, "third"], [SANDBOX, "destroy", "beta"]):
            result = subprocess.run(command, env=self.env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("busy", result.stderr)
        for proc, vm, marker in ((first, "alpha", "one"), (second, "beta", "two")):
            (self.root / vm / "finish").touch()
            out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, err)
            receipt = json.loads(out.splitlines()[-1])
            self.assertEqual(receipt["vm"], vm)
            self.assertEqual(json.loads(Path(receipt["run"]).read_text()), {"ok": True, "vm": vm})
            self.assertIn("+" + marker, Path(receipt["patch"]).read_text())
        self.assertEqual(self.status().count("\tfree"), 2)

    def test_pin_ignores_pool_and_abandoned_lock_metadata(self):
        locks = self.root / ".agy-delegate/locks"
        locks.mkdir(parents=True)
        (locks / "beta").write_text("terminated-job\n")
        proc = self.start(self.commit("only"), AGY_VM="beta")
        self.running("beta", proc)
        self.assertFalse((self.root / "alpha" / "running").exists())
        (self.root / "beta" / "finish").touch()
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(json.loads(out.splitlines()[-1])["vm"], "beta")

    def test_unsigned_member_and_invalid_names(self):
        (self.root / "alpha/unsigned").touch()
        proc = self.start(self.commit("next"))
        self.running("beta", proc)
        (self.root / "beta" / "finish").touch()
        proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0)
        bad = self.start("HEAD", AGY_VM="../other")
        self.assertIn("Invalid VM", bad.communicate()[1])
        self.assertNotEqual(bad.returncode, 0)

    def test_started_vm_does_not_keep_the_lease(self):
        (self.root / "beta/stopped").touch()
        result = subprocess.run([SANDBOX, "setup", "beta"], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(os.kill, int((self.root / "agent").read_text()), 9)
        self.assertEqual(self.status().count("\tfree"), 2)

    def test_lease_holds_when_the_driver_leaks_descriptors(self):
        # With 3 to 8 taken, the lock file opens as descriptor 9 itself.
        leak = "exec " + " ".join(f"{fd}</dev/null" for fd in range(3, 9)) + '; exec "$@"'
        first = subprocess.Popen(["bash", "-c", leak, "_", DELEGATE, self.repo, "one", "--base", self.commit("one")],
                                 env=dict(self.env, AGY_VM="alpha"), text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, first)
        self.running("alpha", first)
        second = self.start("HEAD", AGY_VM="alpha")
        self.assertIn("alpha busy", second.communicate(timeout=10)[1])
        (self.root / "alpha/finish").touch()
        self.assertEqual(first.wait(timeout=10), 0)
        self.assertEqual(self.status().count("\tfree"), 2)

    def test_status_does_not_block_a_job(self):
        (self.root / "alpha/slow").touch()
        status = subprocess.Popen([SANDBOX, "pool", "status"], env=self.env, text=True, stdout=subprocess.PIPE)
        self.addCleanup(self.stop, status)
        for _ in range(200):
            if (self.root / "alpha/checking").exists():
                break
            time.sleep(.05)
        job = self.start(self.commit("one"), AGY_VM="alpha")
        self.running("alpha", job)
        (self.root / "alpha/finish").touch()
        self.assertEqual(job.wait(timeout=10), 0)
        self.assertEqual(status.wait(timeout=10), 0)

    def test_start_failure_shows_the_lima_error(self):
        for name in ("stopped", "broken"):
            (self.root / "alpha" / name).touch()
        failed = self.start(self.commit("one"), AGY_VM="alpha")
        self.assertIn("no disk space", failed.communicate(timeout=10)[1])

    def probe(self, **env):
        result = subprocess.run([SANDBOX, "probe", "alpha"], env=dict(self.env, **env), capture_output=True, text=True)
        return result, (self.root / ".agy-delegate/probes/alpha").read_text().strip()

    def test_probe_passes_only_when_every_existing_peer_was_checked(self):
        result, recorded = self.probe(AGY_VMS="alpha,beta,gamma")
        self.assertEqual((result.returncode, recorded), (0, "passed"), result.stdout + result.stderr)
        self.assertIn("DENIED   host gateway 192.168.7.2", result.stdout)
        self.assertIn("DENIED   pool VM beta direct", result.stdout)
        self.assertIn("ABSENT   pool VM gamma", result.stdout)
        (self.root / "beta/stopped").touch()
        result, recorded = self.probe()
        self.assertEqual((result.returncode, recorded), (1, "not proven"))
        self.assertIn("SKIPPED  pool VM beta (Stopped)", result.stdout)

    def test_only_the_lima_backend_is_accepted(self):
        for value in ("docker", "../lima", "LIMA"):
            for command in ([DELEGATE, self.repo, "task", "--base", self.commit(value)],
                            [SANDBOX, "pool", "status"], [SANDBOX, "destroy", "beta"]):
                result = subprocess.run(command, env=dict(self.env, AGY_BACKEND=value),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, command)
                self.assertIn("supports only: lima", result.stderr)
        explicit = subprocess.check_output([SANDBOX, "pool", "status"], text=True,
                                           env=dict(self.env, AGY_BACKEND="lima"))
        self.assertEqual(explicit, self.status())

    def test_limactl_is_called_only_by_the_backend(self):
        callers = [p.name for p in (ROOT / "scripts").rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts and "limactl" in p.read_text()]
        self.assertEqual(callers, ["backend-lima.sh"])
        # One wrapper closes the lease descriptor, and every operation uses it.
        calls = [line for line in (ROOT / "scripts/lib/backend-lima.sh").read_text().splitlines()
                 if "limactl" in line and not line.startswith("#") and "command -v" not in line]
        self.assertEqual(calls, ['lima() { limactl "$@" 9>&-; }'])
