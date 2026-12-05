#!/bin/bash
# Checks that this host can run the containerlab topology backend. Read-only; prints one line per check and exits
# non-zero when one fails.
#
#   scripts/clab-doctor.sh [LABS_DIR]      (default ~/ntt-labs, or NTT_LABS_DIR; under home because the
#                                           snap Docker bind-mounts only paths there)
#
# Each fix is in ansible/lab-host.yml (make lab-host); this script never changes the host.
set -uo pipefail

labs_dir=${1:-${NTT_LABS_DIR:-$HOME/ntt-labs}}
runner_image=${CLAB_RUNNER_IMAGE:-ghcr.io/srl-labs/clab:${CLAB_VERSION:-0.83.0}}
modules="veth bridge br_netfilter ip_tables vxlan macvlan dummy 8021q sch_netem ip_gre gre ip_vti esp4 af_key"
failed=0

check() {
  local label=$1
  shift
  if "$@" >/dev/null 2>&1; then
    echo "ok       $label"
  else
    echo "MISSING  $label"
    failed=1
  fi
}

check "docker is reachable" docker version
check "runner image $runner_image is pulled" docker image inspect "$runner_image"
check "lab directory $labs_dir exists" test -d "$labs_dir"
check "interface-wait wrapper is installed in $labs_dir/support" test -x "$labs_dir/support/clab-wait-intfs.sh"
check "management network netstream_lab_builder_network exists" docker network inspect netstream_lab_builder_network

loaded=$(cut -d' ' -f1 /proc/modules 2>/dev/null)
for module in $modules; do
  # a module built into the kernel has no /proc/modules line; /sys/module/<name> exists for both
  if grep -qx "$module" <<<"$loaded" || [ -d "/sys/module/$module" ]; then
    echo "ok       kernel module $module"
  else
    echo "MISSING  kernel module $module"
    failed=1
  fi
done

exit "$failed"
