import { describe, it, expect } from "vitest";
import {
  autoLayoutNodes,
  getAllAvailableNetworks,
  getCommonNetworks,
  getNodeNetworks,
  isDuplicateNode,
  nextFreeAddress,
} from "./topologyUtils";
import type { TopologyNode } from "../types/topology";

const node = (overrides: Partial<TopologyNode> & Pick<TopologyNode, "id" | "type">): TopologyNode => ({
  label: overrides.id,
  position: { x: 0, y: 0 },
  data: { name: overrides.id },
  ...overrides,
});

describe("getNodeNetworks", () => {
  it("returns an empty list for a missing node or node without networks", () => {
    expect(getNodeNetworks(undefined)).toEqual([]);
    expect(getNodeNetworks(node({ id: "a", type: "daemon" }))).toEqual([]);
  });

  it("accepts both plain names and network info objects", () => {
    const n = node({
      id: "a",
      type: "daemon",
      data: { name: "a", networks: ["lan", { name: "wan", ips: ["10.0.0.1"] }] },
    });
    expect(getNodeNetworks(n)).toEqual(["lan", "wan"]);
  });
});

describe("getCommonNetworks", () => {
  it("returns the networks both nodes are attached to", () => {
    const a = node({ id: "a", type: "daemon", data: { name: "a", networks: ["lan", "wan"] } });
    const b = node({ id: "b", type: "host", data: { name: "b", networks: [{ name: "wan", ips: [] }, "dmz"] } });
    expect(getCommonNetworks(a, b)).toEqual(["wan"]);
  });

  it("returns nothing when either node is missing", () => {
    expect(getCommonNetworks(undefined, node({ id: "b", type: "host" }))).toEqual([]);
  });
});

describe("getAllAvailableNetworks", () => {
  it("merges topology details, local networks and network nodes without duplicates", () => {
    const result = getAllAvailableNetworks(
      [{ id: "1", name: "local" }],
      [node({ id: "n", type: "network", label: "canvas" }), node({ id: "d", type: "daemon", label: "ignored" })],
      [{ name: "remote" }, { name: "local" }],
    );
    expect(result.sort()).toEqual(["canvas", "local", "remote"]);
  });
});

describe("isDuplicateNode", () => {
  it("matches on type, id and name", () => {
    const nodes = [node({ id: "x", type: "daemon", data: { id: "1", name: "r1" } })];
    expect(isDuplicateNode(nodes, "daemon", { id: "1", name: "r1" })).toBe(true);
    expect(isDuplicateNode(nodes, "host", { id: "1", name: "r1" })).toBe(false);
    expect(isDuplicateNode(nodes, "daemon", { id: "2", name: "r1" })).toBe(false);
  });

  it("accepts external nodes", () => {
    const nodes = [node({ id: "e", type: "external_node", data: { name: "ext" } })];
    expect(isDuplicateNode(nodes, "external_node", { name: "ext" })).toBe(true);
  });
});

describe("autoLayoutNodes", () => {
  it("places each node type in its own band", () => {
    const laid = autoLayoutNodes(
      [
        node({ id: "net", type: "network" }),
        node({ id: "d", type: "daemon" }),
        node({ id: "h", type: "host" }),
        node({ id: "e", type: "external_node" }),
      ],
      1000,
      800,
    );
    const byId = Object.fromEntries(laid.map((n) => [n.id, n.position]));
    expect(byId.net).toEqual({ x: 500, y: 100 });
    expect(byId.d).toEqual({ x: 500, y: 400 });
    expect(byId.h).toEqual({ x: 500, y: 650 });
    expect(byId.e).toEqual({ x: 850, y: 150 });
  });
});

describe("nextFreeAddress", () => {
  it("starts at .10 and skips the addresses in use", () => {
    expect(nextFreeAddress("10.79.1.0/24", [])).toBe("10.79.1.10");
    expect(nextFreeAddress("10.79.1.0/24", ["10.79.1.10", "10.79.1.11"])).toBe("10.79.1.12");
  });

  it("returns undefined for a subnet that is not a dotted quad or is full", () => {
    expect(nextFreeAddress("fd00::/64", [])).toBeUndefined();
    const all = Array.from({ length: 245 }, (_, i) => `10.0.0.${i + 10}`);
    expect(nextFreeAddress("10.0.0.0/24", all)).toBeUndefined();
  });
});
