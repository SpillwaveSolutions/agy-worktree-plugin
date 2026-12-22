#!/bin/bash
# The Lima backend: every VM operation of the plugin goes through these functions.
# A later backend is one new file with the same functions, plus its name in vm-pool.py.
#
# Shell callers source this file. vm-pool.py runs it: backend-lima.sh <function> [args...]
# The caller holds the VM lease on file descriptor 9.

vm_check() { command -v limactl >/dev/null || { echo "Install Lima first: brew install lima" >&2; return 1; }; }
# Print the VM state (Running, Stopped, ...), or "missing".
vm_state() { local s; s=$(limactl list --format '{{.Status}}' "$1" 2>/dev/null) || s=; echo "${s:-missing}"; }
vm_describe() { limactl list "$1" 2>/dev/null; }
vm_create() { limactl create --name "$1" --tty=false "$2"; }
# The Lima host agent stays in the background after this call. It must not inherit the lease.
vm_start() { limactl start "$1" 9>&-; }
vm_delete() { limactl delete -f "$1"; }
# vm_copy_in <vm> <host-file> <guest-path>
vm_copy_in() { limactl copy "$2" "$1:$3"; }
# Run a command in the VM as the admin user, as root, or as the worker.
vm_admin() { local vm=$1; shift; limactl shell "$vm" "$@"; }
vm_root() { local vm=$1; shift; limactl shell "$vm" sudo "$@"; }
vm_worker() { local vm=$1; shift; limactl shell "$vm" w-run "$@"; }
# Stop every worker process in this VM only.
vm_stop_worker() { vm_root "$1" pkill -KILL -u worker; }
# vm_peer_endpoint <vm> <peer>: print "<address> <port>" where <vm> would reach the SSH server of <peer>.
# Lima guests share one NAT address, so the forwarded port on the host gateway identifies the peer.
vm_peer_endpoint() {
  local gateway port
  gateway=$(vm_admin "$1" getent ahostsv4 host.lima.internal | awk 'NR==1 {print $1}')
  port=$(limactl list --format '{{.SSHLocalPort}}' "$2")
  [[ "$gateway" =~ ^[0-9]+(\.[0-9]+){3}$ && "$port" =~ ^[1-9][0-9]*$ ]] || { echo "Could not find the endpoint of $2" >&2; return 1; }
  echo "$gateway $port"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -euo pipefail
  "$@"
fi
