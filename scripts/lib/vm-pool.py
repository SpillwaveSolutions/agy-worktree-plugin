"""Select and lease a pool VM. The kernel releases a lease on process exit."""

import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

STATE = Path.home() / ".agy-delegate"
DEFAULT_POOL = "agy-sandbox,agy-sandbox-2,agy-sandbox-3"
BACKENDS = ("lima",)
LEASE_FD = 9  # The job shell holds the lease here. backend-*.sh closes it for every VM process.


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
    for _ in range(5):  # pool status holds a free lease for an instant. Do not report that as busy.
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            time.sleep(.02)
        else:
            stream.truncate(0)  # Remove the metadata of an earlier holder.
            return stream
    stream.close()
    return None


def holder(vm):
    """Return the job or action that holds the lease, or None when the VM is free."""
    stream = lease(vm)
    if stream is None:
        return (STATE / "locks" / vm).read_text().strip() or "starting"
    stream.close()
    return None


def run_locked(stream, vm, job, command):
    stream.write(job + "\n")
    stream.flush()
    os.dup2(stream.fileno(), LEASE_FD)
    # When the lock file is already descriptor 9, dup2 does nothing and exec would drop the lease.
    os.set_inheritable(LEASE_FD, True)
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
    # Use a file, not a pipe: a background VM process that keeps a pipe open would block this call.
    with tempfile.TemporaryFile("w+") as errors:
        result = subprocess.run(["bash", script, function, *args], text=True, stdout=subprocess.PIPE, stderr=errors)
        errors.seek(0)
        result.stderr = errors.read().strip()
    return result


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
                if status != "Running":
                    started = backend("vm_start", vm)
                    if started.returncode:
                        reasons.append(vm + " could not start: " + (started.stderr.splitlines() or ["no error text"])[-1])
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
        authentication = "unknown"
        job = holder(vm)
        if job is None and status == "Running":
            # Do not hold the lease here, because a job must not wait for this check.
            if signed_in(vm):
                authentication = "signed in"
            else:
                authentication = "check failed"
                job = holder(vm)  # A job that started in the meantime stops this check.
        if job and re.match(r"[0-9]{8}-[0-9]{6}-", job):
            authentication = "signed in (at job start)"  # delegate() checks the sign-in before each job.
        occupancy = "busy " + job if job else "free"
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
