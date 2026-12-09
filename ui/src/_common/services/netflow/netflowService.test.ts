import { afterEach, describe, expect, it, vi } from "vitest";
import { netflowService } from "./netflowService";

afterEach(() => vi.restoreAllMocks());

describe("netflowService.getNetFlowDataFromMultipleClients", () => {
  it("keys each client's data, or its Error, by URL", async () => {
    netflowService.setContainerManagerUrl("http://cm");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/netflow/flows?limit=50")) return new Response(JSON.stringify({ flows: [] }));
      return new Response(JSON.stringify({ total_flows: 0 }));
    });
    const out = await netflowService.getNetFlowDataFromMultipleClients(["http://ok"]);
    expect(Object.keys(out)).toEqual(["http://ok"]);
    expect(out["http://ok"]).not.toBeInstanceOf(Error);
  });
});
