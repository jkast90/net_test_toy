import { describe, it, expect } from "vitest";
import { renderHook } from "@testing-library/react";
import { useTopologyGRENodes } from "./useTopologyGRENodes";
import type { TopologyDetails, NetworkInterface } from "../../_common/services/topology/types";
import type { DaemonWithInterfaces } from "../types/topology";

const emptyDetails: TopologyDetails = {
  topology: { name: "t", description: null, active: 1, created_at: "", updated_at: "" },
  networks: [],
  nodes: [],
  bgp_sessions: [],
  gre_links: [],
  daemons: [],
  hosts: [],
  external_nodes: [],
  connections: [],
  bgp_peers: [],
  bgp_routes: [],
  gre_tunnels: [],
  taps: [],
  triggers: [],
};

const iface = (network: string, ipv4: string): NetworkInterface => ({ network, ipv4, gateway: "", mac: "" });

describe("useTopologyGRENodes", () => {
  it("returns nothing without data", () => {
    const { result } = renderHook(() =>
      useTopologyGRENodes({ daemonsWithInterfaces: undefined, topologyDetails: null }),
    );
    expect(result.current).toEqual([]);
  });

  it("groups interface IPs per network for daemons and hosts and lists external nodes", () => {
    const daemons: DaemonWithInterfaces[] = [
      {
        id: "r1",
        name: "r1",
        daemon_type: "gobgp",
        type: "gobgp",
        router_id: "1.1.1.1",
        interfaces: [iface("lan", "10.0.0.1"), iface("lan", "10.0.0.2"), iface("wan", ""), iface("", "1.1.1.1")],
      },
    ];
    const details: TopologyDetails = {
      ...emptyDetails,
      hosts: [
        {
          id: "h1",
          name: "h1",
          status: "running",
          gateway_daemon: "r1",
          gateway_ip: "10.0.0.1",
          loopback_ip: "",
          loopback_network: "24",
          interfaces: [iface("lan", "10.0.0.9")],
        },
      ],
      external_nodes: [{ name: "ext" }],
    };

    const { result } = renderHook(() =>
      useTopologyGRENodes({ daemonsWithInterfaces: daemons, topologyDetails: details }),
    );

    expect(result.current).toEqual([
      { name: "r1", type: "daemon", networks: [{ name: "lan", ips: ["10.0.0.1", "10.0.0.2"] }], router_id: "1.1.1.1" },
      { name: "h1", type: "host", networks: [{ name: "lan", ips: ["10.0.0.9"] }] },
      { name: "ext", type: "external_node", networks: [] },
    ]);
  });
});
