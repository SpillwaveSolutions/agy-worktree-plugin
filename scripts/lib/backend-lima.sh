#!/bin/bash
# The Lima backend: every VM operation of the plugin goes through these functions.
# A later backend is one new file with the same functions, plus its name in vm-pool.py.
#
# Shell callers source this file. vm-pool.py runs it: backend-lima.sh <function> [args...]
# The caller holds the VM lease on file descriptor 9. No Lima process may inherit it, because the host agent
# or an SSH connection can stay in the background and keep the VM busy. All calls go through this wrapper.
lima() { limactl "$@" 9>&-; }

vm_check() { command -v limactl >/dev/null || { echo "Install Lima first: brew install lima" >&2; return 1; }; }
# Print the VM state (Running, Stopped, ...), or "missing".
vm_state() { local s; s=$(lima list --format '{{.Status}}' "$1" 2>/dev/null) || s=; echo "${s:-missing}"; }
vm_describe() { lima list "$1" 2>/dev/null; }
vm_create() { lima create --name "$1" --tty=false "$2"; }
vm_start() { lima start "$1"; }
vm_delete() { lima delete -f "$1"; }
# vm_copy_in <vm> <host-file> <guest-path>
vm_copy_in() { lima copy "$2" "$1:$3"; }
# Run a command in the VM as the admin user, as root, or as the worker.
vm_admin() { local vm=$1; shift; lima shell "$vm" "$@"; }
vm_root() { local vm=$1; shift; lima shell "$vm" sudo "$@"; }
vm_worker() { local vm=$1; shift; lima shell "$vm" w-run "$@"; }
# Stop every worker process in this VM only.
vm_stop_worker() { vm_root "$1" pkill -KILL -u worker; }
# Print the address of the host as <vm> sees it.
vm_gateway() { vm_admin "$1" getent ahostsv4 host.lima.internal | awk 'NR==1 {print $1}'; }
# vm_peer_endpoint <vm> <peer>: print "<address> <port>" where <vm> would reach the SSH server of <peer>.
# Lima guests share one NAT address, so the forwarded port on the host gateway identifies the peer.
vm_peer_endpoint() {
  local gateway port
  gateway=$(vm_gateway "$1")
  port=$(lima list --format '{{.SSHLocalPort}}' "$2")
  [[ "$gateway" =~ ^[0-9]+(\.[0-9]+){3}$ && "$port" =~ ^[1-9][0-9]*$ ]] || { echo "Could not find the endpoint of $2" >&2; return 1; }
  echo "$gateway $port"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -euo pipefail
  "$@"
fi
