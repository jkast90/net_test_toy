/**
 * Topology GRE Nodes Hook
 * Computes available nodes for GRE tunnel creation
 */

import { useMemo } from "react";
import type { NetworkInterface, TopologyDetails } from "../../_common/services/topology/types";
import type { DaemonWithInterfaces } from "../types/topology";

/** Group interface IPs by network name, skipping interfaces without a network or address. */
const groupIpsByNetwork = (interfaces: NetworkInterface[] | undefined): GRENode["networks"] => {
  const networkMap = new Map<string, string[]>();
  interfaces?.forEach((iface) => {
    if (iface.network && iface.ipv4) {
      const ips = networkMap.get(iface.network) ?? [];
      ips.push(iface.ipv4);
      networkMap.set(iface.network, ips);
    }
  });
  return Array.from(networkMap.entries()).map(([name, ips]) => ({ name, ips }));
};

export interface GRENode {
  name: string;
  type: "daemon" | "host" | "external_node";
  networks: Array<{ name: string; ips: string[] }>;
  router_id?: string;
}

export interface UseTopologyGRENodesOptions {
  daemonsWithInterfaces: DaemonWithInterfaces[] | undefined;
  topologyDetails: TopologyDetails | null | undefined;
}

export const useTopologyGRENodes = (options: UseTopologyGRENodesOptions): GRENode[] => {
  const { daemonsWithInterfaces, topologyDetails } = options;

  return useMemo(() => {
    const nodes: GRENode[] = [];

    // Add daemons
    daemonsWithInterfaces?.forEach((daemon) => {
      nodes.push({
        name: daemon.name,
        type: "daemon",
        networks: groupIpsByNetwork(daemon.interfaces),
        router_id: daemon.router_id,
      });
    });

    // Add hosts
    topologyDetails?.hosts?.forEach((host) => {
      nodes.push({
        name: host.name,
        type: "host",
        networks: groupIpsByNetwork(host.interfaces),
      });
    });

    // Add external nodes (they don't have networks in this context)
    topologyDetails?.external_nodes?.forEach((externalNode) => {
      nodes.push({
        name: externalNode.name,
        type: "external_node",
        networks: [],
      });
    });

    return nodes;
  }, [daemonsWithInterfaces, topologyDetails]);
};
