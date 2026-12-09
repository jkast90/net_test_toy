/**
 * Topology Builder Type Definitions
 */

import type { BGPSession, GRELink, NetworkInterface } from "../../_common/services/topology/types";

export interface Position {
  x: number;
  y: number;
}

/**
 * Backend record a canvas node was built from (unified node, network, or a daemon/host dragged from
 * the sidebar). Which fields are present depends on the node type.
 */
export interface TopologyNodeData {
  id?: string;
  name: string;
  type?: string;
  daemon_type?: string;
  asn?: number | string;
  router_id?: string;
  ip_address?: string;
  container_ip?: string;
  loopback_ip?: string;
  subnet?: string;
  gateway?: string;
  color?: string;
  network?: string;
  gateway_daemon?: string;
  gateway_ip?: string;
  loopback_network?: string;
  networks?: (NetworkInfo | string)[];
  interfaces?: NetworkInterface[];
}

/** One side of a BGP peering as recorded on a link. */
export interface BGPPeerSide {
  local_daemon?: string;
  peer_ip?: string;
  local_ip?: string;
  local_asn?: number | string;
}

/** Link-specific data: BGP session info for deployment, GRE tunnel info for teardown. */
export interface TopologyLinkData {
  session?: BGPSession;
  sessionId?: number;
  link?: GRELink;
  linkId?: number;
  sourcePeer?: BGPPeerSide;
  targetPeer?: BGPPeerSide;
  container_name?: string;
  tunnel_name?: string;
  reciprocalContainerName?: string;
  reciprocalTunnelName?: string;
}

/** One end of a GRE tunnel being configured. */
export interface GRETunnelEndpoint {
  name: string;
  type: "daemon" | "host" | "external_node";
  interfaces?: NetworkInterface[];
}

/** A trigger as the topology API returns it (flat fields; `enabled` arrives as boolean or 0/1). */
export interface FlatTrigger {
  id: number;
  name: string;
  enabled: boolean | number;
  min_kbps?: string;
  min_mbps?: string;
  min_pps?: string;
  src_addr?: string;
  dst_addr?: string;
  src_or_dst_addr?: string;
  protocol?: string;
  action_type: string;
  action_message?: string;
  rate_limit_kbps?: string;
}

/** A daemon of the active topology together with its network interfaces. */
export interface DaemonWithInterfaces {
  id: string;
  name: string;
  daemon_type: string;
  type: string;
  router_id?: string;
  ip_address?: string;
  interfaces: NetworkInterface[];
}

export interface TopologyNode {
  id: string;
  type: "daemon" | "host" | "network" | "external_node";
  label: string;
  position: Position;
  data: TopologyNodeData;
  asn?: number;
  color?: string;
}

export interface TopologyLink {
  id: string;
  source: string;
  target: string;
  type: "network" | "bgp" | "gre";
  label?: string;
  color?: string;
  width?: number;
  sourceLabel?: string; // Label to show 1/3 from source
  targetLabel?: string; // Label to show 1/3 from target
  arc?: number; // Custom arc value for line curvature (BGP sessions only)
  data?: TopologyLinkData; // Link-specific data (e.g., BGP peer info for deployment, GRE tunnel info)
}

export interface TopologyNetwork {
  id: string;
  name: string;
  subnet?: string;
  gateway?: string;
}

export interface NetworkInfo {
  name: string;
  ips: string[];
}

export interface LabDaemon {
  id: string;
  name: string;
  status: string;
  daemon_type: string;
  asn: string;
  router_id: string;
  ip_address: string;
  api_port: string;
  created: string;
  networks?: (NetworkInfo | string)[];
}

export interface LabHost {
  id: string;
  name: string;
  status: string;
  gateway_daemon: string;
  gateway_ip: string;
  loopback_ip: string;
  loopback_network: string;
  container_ip: string;
  networks?: (NetworkInfo | string)[];
  created: string;
}

export type InteractionMode =
  "select" | "add-link" | "add-bgp-neighbor" | "add-network" | "add-gre-tunnel" | "add-tap" | "quick-test";
