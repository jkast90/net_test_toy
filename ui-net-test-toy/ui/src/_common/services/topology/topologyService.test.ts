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
