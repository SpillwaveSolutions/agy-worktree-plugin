"""Select and lease a pool VM. The kernel releases a lease on process exit."""

import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

STATE = Path.home() / ".agy-delegate"
DEFAULT_POOL = "agy-sandbox,agy-sandbox-2,agy-sandbox-3"
BACKENDS = ("lima",)
LEASE_FD = 9  # backend-*.sh closes this descriptor for background VM processes.


def names(value):
    pool = value.split(",")
    if any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", vm) for vm in pool):
        raise ValueError("Invalid VM name in " + repr(value))
    return list(dict.fromkeys(pool))


def lease(vm):
    path = STATE / "locks" / vm
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the inode stable. Unlinking would allow two simultaneous locks.
    stream = path.open("a+")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    return stream


def run_locked(stream, vm, job, command):
    stream.seek(0)
    stream.truncate()
    stream.write(job + "\n")
    stream.flush()
    os.dup2(stream.fileno(), LEASE_FD)
    os.execvp("bash", ["bash", command[0], vm, job, *command[1:]])


def select_backend():
    name = os.getenv("AGY_BACKEND") or "lima"
    if name not in BACKENDS:
        print(f"Unsupported AGY_BACKEND {name!r}. This version supports only: " + ", ".join(BACKENDS),
              file=sys.stderr)
        sys.exit(2)
    os.environ["AGY_BACKEND"] = name  # run-job and manage-vm source backend-$AGY_BACKEND.sh.


def backend(function, *args):
    script = Path(__file__).with_name("backend-" + os.environ["AGY_BACKEND"] + ".sh")
    return subprocess.run(["bash", script, function, *args], text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL)


def state(vm):
    return backend("vm_state", vm).stdout.strip() or "missing"


def signed_in(vm):
    return backend("vm_worker", vm, "agy", "usage").returncode == 0


def delegate(command):
    candidates = names(os.getenv("AGY_VM") or os.getenv("AGY_VMS") or DEFAULT_POOL)
    wait = os.getenv("AGY_POOL_WAIT", "600")
    if not re.fullmatch(r"[0-9]+", wait):
        raise ValueError("AGY_POOL_WAIT must be nonnegative seconds")
    end = time.monotonic() + int(wait)
    job = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex
    if (STATE / "lock").exists():
        sys.exit("A legacy agy-delegate global lock exists. Finish the older driver before using the VM pool.")
    while True:
        busy = False
        reasons = []
        for vm in candidates:
            stream = lease(vm)
            if stream is None:
                busy = True
                reasons.append(vm + " busy")
                continue
            with stream:
                status = state(vm)
                if status == "missing":
                    reasons.append(vm + " missing")
                    continue
                if status != "Running" and backend("vm_start", vm).returncode:
                    reasons.append(vm + " could not start")
                    continue
                if not signed_in(vm):
                    reasons.append(vm + " sign-in or quota check failed")
                    continue
                run_locked(stream, vm, job, command)
        if not busy or time.monotonic() >= end:
            sys.exit("No available pool VM (" + ", ".join(reasons) +
                     "). Use agy-sandbox pool status; setup and signin provision a member.")
        time.sleep(min(1, max(0, end - time.monotonic())))


def pool_status():
    print("VM\tSTATE\tSIGN-IN\tLAST PROBE\tLEASE")
    for vm in names(os.getenv("AGY_VMS") or DEFAULT_POOL):
        status = state(vm)
        stream = lease(vm)
        authentication = "unknown"
        if stream is None:
            job = (STATE / "locks" / vm).read_text().strip()
            occupancy = "busy " + job
        else:
            with stream:
                occupancy = "free"
                if status == "Running":
                    authentication = "signed in" if signed_in(vm) else "check failed"
        probe = STATE / "probes" / vm
        last = probe.read_text().strip() if status != "missing" and probe.exists() else "unknown"
        print(vm, status, authentication, last, occupancy, sep="\t")


def main():
    mode, *args = sys.argv[1:]
    select_backend()
    if mode == "delegate":
        delegate(args)
    elif mode == "status":
        pool_status()
    elif mode == "maintenance":
        vm, action, script = args
        names(vm)
        if "," in vm:
            raise ValueError("Provide one VM name")
        stream = lease(vm)
        if stream is None:
            sys.exit(vm + " is busy")
        with stream:
            run_locked(stream, vm, action, [script])
    else:
        sys.exit("Unknown pool operation")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
