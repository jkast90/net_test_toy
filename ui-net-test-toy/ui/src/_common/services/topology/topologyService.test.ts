import { afterEach, describe, expect, it, vi } from "vitest";
import { topologyService } from "./topologyService";

afterEach(() => vi.restoreAllMocks());

const mockFetch = () =>
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response("{}", { status: 200 }));

// The container manager takes a topology's name in the path and its settings in the query string
// (POST and PATCH /topologies/{name}); there is no POST /topologies.
describe("topologyService create and update", () => {
  it("creates a topology by name with the description and management network as query parameters", async () => {
    const fetchMock = mockFetch();
    const result = await topologyService.createTopology(
      { name: "lab 1", description: "two peers", management_network: "mgmt" },
      "http://cm",
    );
    expect(result.success).toBe(true);
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toBe("http://cm/topologies/lab%201?description=two+peers&management_network=mgmt");
    expect(init?.method).toBe("POST");
  });

  it("leaves the query string out when there are no settings", async () => {
    const fetchMock = mockFetch();
    await topologyService.createTopology({ name: "lab" }, "http://cm");
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe("http://cm/topologies/lab");
  });

  it("updates a topology with PATCH", async () => {
    const fetchMock = mockFetch();
    await topologyService.updateTopology("lab", { description: "new" }, "http://cm");
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toBe("http://cm/topologies/lab?description=new");
    expect(init?.method).toBe("PATCH");
  });
});

describe("topologyService.getTopologyDetails", () => {
  it("folds the daemons and hosts the manager lists into the nodes the canvas draws", async () => {
    const details = {
      topology: { name: "lab" },
      networks: [],
      nodes: [],
      daemons: [
        {
          name: "frr1",
          type: "frr",
          asn: 65102,
          router_id: "192.168.70.11",
          ip_address: "192.168.70.11",
          interfaces: [],
          map_x: null,
          color: "#4CAF50",
        },
      ],
      hosts: [{ name: "h1", gateway_daemon: "frr1", gateway_ip: "10.0.0.1", loopback_ip: "10.9.0.1", interfaces: [] }],
      external_nodes: [{ name: "ext1" }],
      bgp_sessions: [],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify(details), { status: 200 }),
    );
    const result = await topologyService.getTopologyDetails("lab", "http://cm");
    expect(result.nodes.map((n) => [n.name, n.node_type])).toEqual([
      ["frr1", "daemon"],
      ["h1", "host"],
      ["ext1", "external"],
    ]);
    expect(result.nodes[0]).toMatchObject({ daemon_type: "frr", asn: 65102, color: "#4CAF50", map_x: undefined });
  });

  it("keeps a node that is listed both ways once", async () => {
    const details = {
      topology: { name: "lab" },
      networks: [],
      nodes: [{ name: "frr1", node_type: "daemon", daemon_type: "frr" }],
      daemons: [{ name: "frr1", type: "frr", asn: 1, router_id: "r", ip_address: "i" }],
      hosts: [],
      external_nodes: [],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify(details), { status: 200 }),
    );
    const result = await topologyService.getTopologyDetails("lab", "http://cm");
    expect(result.nodes).toHaveLength(1);
  });
});
