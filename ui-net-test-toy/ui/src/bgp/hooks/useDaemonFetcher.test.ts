import { describe, it, expect } from "vitest";
import { renderHook } from "@testing-library/react";
import { toDaemonType, useDaemonFetcher } from "./useDaemonFetcher";

describe("toDaemonType", () => {
  it("narrows known daemon types and rejects others", () => {
    expect(toDaemonType("frr")).toBe("frr");
    expect(toDaemonType("gobgp")).toBe("gobgp");
    expect(toDaemonType("external_node")).toBeUndefined();
  });
});

describe("useDaemonFetcher in topology-only mode", () => {
  it("builds synthetic daemons that keep the node's own type", () => {
    const initialSource = {
      router_id: "1.1.1.1",
      daemon_type: "gobgp",
      name: "r1",
      asn: 65001,
      interfaces: [{ network: "lan", ipv4: "10.0.0.1", gateway: "10.0.0.254" }],
    };
    const initialTarget = { router_id: "ext", daemon_type: "external_node", name: "ext" };

    const { result } = renderHook(() =>
      useDaemonFetcher({
        clients: [],
        currentHostUrl: "",
        saveToTopologyOnly: true,
        topologyHostUrl: "http://cm",
        initialSource,
        initialTarget,
      }),
    );

    const [source, target] = result.current.availableDaemons;
    expect(source.routerId).toBe("1.1.1.1");
    expect(source.networks).toEqual([{ name: "lan", ips: ["10.0.0.1"] }]);
    expect(target.daemon.type).toBe("external_node");
    expect(target.asn).toBe(65000);
    expect(source.client.baseUrl).toBe("http://cm");
  });
});
