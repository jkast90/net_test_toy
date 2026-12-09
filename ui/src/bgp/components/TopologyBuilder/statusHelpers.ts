/**
 * Status helpers for topology items
 * Derive a display status for nodes, BGP sessions and GRE tunnels from the app config
 */

import type { TopologyLinkData } from "../../types/topology";

export type NodeStatus = "saved" | "running" | "down" | "established" | "idle" | "active" | "connect";

/** A container (daemon or host) as the app config lists it. */
interface ConfiguredContainer {
  name: string;
  status: string;
  networks?: Array<{ name: string } | string>;
}

/** The part of the app config the status helpers read. */
export interface StatusConfig {
  daemons?: ConfiguredContainer[];
  hosts?: ConfiguredContainer[];
}

const isOnNetwork = (container: ConfiguredContainer, networkName: string): boolean =>
  container.networks?.some((n) => typeof n !== "string" && n.name === networkName) ?? false;

/**
 * Helper function to get status for a node
 */
export const getNodeStatus = (
  nodeName: string,
  nodeType: "daemon" | "host" | "network",
  appConfig: StatusConfig | null | undefined,
): NodeStatus => {
  if (nodeType === "daemon") {
    const daemon = appConfig?.daemons?.find((d) => d.name === nodeName);
    if (!daemon) return "saved";
    return daemon.status === "running" ? "running" : "down";
  } else if (nodeType === "host") {
    const host = appConfig?.hosts?.find((h) => h.name === nodeName);
    if (!host) return "saved";
    return host.status === "running" ? "running" : "down";
  } else if (nodeType === "network") {
    // For networks, check if at least one daemon or host is connected to it and running
    // This indicates the network has been deployed/created in Docker
    const daemonsOnNetwork =
      appConfig?.daemons?.filter((d) => isOnNetwork(d, nodeName) && d.status === "running") ?? [];
    const hostsOnNetwork = appConfig?.hosts?.filter((h) => isOnNetwork(h, nodeName) && h.status === "running") ?? [];

    // If any running containers are connected, network must be deployed
    return daemonsOnNetwork.length > 0 || hostsOnNetwork.length > 0 ? "running" : "saved";
  }
  return "saved";
};

/**
 * Helper to check if a container is running
 */
const checkContainerRunning = (containerName: string, appConfig: StatusConfig): boolean => {
  // Check in daemons
  const daemon = appConfig.daemons?.find((d) => d.name === containerName);
  if (daemon) {
    return daemon.status === "running";
  }

  // Check in hosts
  const host = appConfig.hosts?.find((h) => h.name === containerName);
  if (host) {
    return host.status === "running";
  }

  return false;
};

/**
 * Helper function to get GRE tunnel status
 * Checks if both sides of the tunnel are deployed
 */
export const getGRETunnelStatus = (
  linkData: TopologyLinkData | undefined,
  appConfig: StatusConfig | null | undefined,
): NodeStatus => {
  if (!linkData || !appConfig) {
    return "saved";
  }

  // linkData contains tunnel information with container_name
  const containerName = linkData.container_name;
  const reciprocalContainerName = linkData.reciprocalContainerName;

  if (!containerName) {
    return "saved";
  }

  // Check if the source container is running
  const sourceRunning = checkContainerRunning(containerName, appConfig);

  // If we have reciprocal info, check both sides
  if (reciprocalContainerName) {
    const targetRunning = checkContainerRunning(reciprocalContainerName, appConfig);

    // Both sides must be running for tunnel to be up
    if (sourceRunning && targetRunning) {
      return "established"; // Use 'established' for up tunnels (green)
    } else if (!sourceRunning && !targetRunning) {
      return "down"; // Both sides down
    } else {
      return "idle"; // One side down (orange)
    }
  }

  // Only source info available
  return sourceRunning ? "running" : "down";
};
