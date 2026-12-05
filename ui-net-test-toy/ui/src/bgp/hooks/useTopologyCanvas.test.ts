import { describe, it, expect, beforeEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useTopologyCanvas } from "./useTopologyCanvas";
import type { TopologyNode } from "../types/topology";

const daemon: TopologyNode = {
  id: "daemon-r1",
  type: "daemon",
  label: "r1",
  position: { x: 10, y: 20 },
  data: { id: "1", name: "r1" },
};

describe("useTopologyCanvas", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("rejects duplicate nodes of the same type, id and name", () => {
    const { result } = renderHook(() => useTopologyCanvas());
    act(() => {
      expect(result.current.addNode(daemon)).toEqual({ success: true });
    });
    let second: { success: boolean; error?: string } = { success: true };
    act(() => {
      second = result.current.addNode({ ...daemon, id: "daemon-r1-copy" });
    });
    expect(second.success).toBe(false);
    expect(second.error).toContain("already on the topology");
    expect(result.current.nodes).toHaveLength(1);
  });

  it("accepts external nodes", () => {
    const { result } = renderHook(() => useTopologyCanvas());
    act(() => {
      result.current.addNode({ ...daemon, id: "external-x", type: "external_node", data: { name: "x" } });
    });
    expect(result.current.nodes.map((n) => n.type)).toEqual(["external_node"]);
  });

  it("round-trips a saved topology through localStorage", () => {
    const { result } = renderHook(() => useTopologyCanvas());
    act(() => {
      result.current.addNode(daemon);
    });
    act(() => {
      result.current.saveTopologyToStorage("lab");
    });
    expect(result.current.getSavedTopologies()).toEqual(["lab"]);

    act(() => {
      result.current.clearTopology();
    });
    expect(result.current.nodes).toEqual([]);

    let loaded = false;
    act(() => {
      loaded = result.current.loadTopologyFromStorage("lab");
    });
    expect(loaded).toBe(true);
    expect(result.current.nodes).toEqual([daemon]);
  });

  it("reports a missing saved topology", () => {
    const { result } = renderHook(() => useTopologyCanvas());
    expect(result.current.loadTopologyFromStorage("nope")).toBe(false);
  });
});
