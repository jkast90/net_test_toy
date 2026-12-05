#!/bin/sh
# Bind-mounted read-only at /clab/wait-intfs.sh in every daemon/host node and used as
#   cmd: /clab/wait-intfs.sh /entrypoint.sh
# Why: containerlab starts the container first and attaches the data links afterwards
# (core/deploy.go createNodes -> node Deploy = CreateContainer+StartContainer, links are wired in the
# create-links stage). The unified images' entrypoints loop over eth0..eth3 once at start-up (softflowd) and
# FRR/GoBGP read interface addresses early, so they must not start before the links exist.
# CLAB_INTFS is exported by containerlab's linux kind = number of data links of this node
# (nodes/linux/linux.go: Env[ClabEnvIntfs] = len(GetEndpoints())).
# Interfaces added later (live apply) are NOT waited for; the manager re-runs its idempotent
# "configure" step (addresses, GRE, softflowd) after every apply instead.
want="${CLAB_INTFS:-0}"
deadline=$(( $(date +%s) + ${CLAB_WAIT_INTFS_TIMEOUT:-60} ))
while :; do
  have=0
  for p in /sys/class/net/eth*; do
    [ -e "$p" ] || continue
    [ "$(basename "$p")" = "eth0" ] && continue
    have=$((have + 1))
  done
  [ "$have" -ge "$want" ] && break
  [ "$(date +%s)" -ge "$deadline" ] && { echo "clab-wait-intfs: gave up waiting for $want data interfaces (have $have)" >&2; break; }
  sleep 0.5
done
exec "$@"
