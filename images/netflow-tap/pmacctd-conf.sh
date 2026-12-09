#!/bin/bash
# Prints the tap's pmacctd configuration. The tap exports like the nodes' softflowd does (api-container's NetFlow
# timeouts): pmacct's defaults (ICMP 300 s, TCP 3600 s, expiry scan every 60 s) put a ping in the collector 5 minutes
# late and a long TCP flow not at all. Override the timeouts with NFPROBE_TIMEOUTS.
set -e

COLLECTOR_IP=${COLLECTOR_IP:-"172.22.0.3"}
COLLECTOR_PORT=${COLLECTOR_PORT:-2055}
NETFLOW_VERSION=${NETFLOW_VERSION:-5}
NFPROBE_TIMEOUTS=${NFPROBE_TIMEOUTS:-"tcp=60:tcp.rst=10:tcp.fin=10:udp=30:icmp=30:general=30:maxlife=60:expint=10"}

cat <<EOF
!
! pmacctd configuration for NetFlow export
!
daemonize: false
promisc: true
pcap_filter: ip
aggregate: src_host, dst_host, src_port, dst_port, proto, tos
plugins: nfprobe
nfprobe_receiver: ${COLLECTOR_IP}:${COLLECTOR_PORT}
nfprobe_version: ${NETFLOW_VERSION}
nfprobe_engine: 0:0
nfprobe_timeouts: ${NFPROBE_TIMEOUTS}
EOF
