import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchWrapper } from "./fetchWrapper";

const respond = (body: string, init: ResponseInit = { status: 200 }) =>
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(body, init));

afterEach(() => vi.restoreAllMocks());

describe("fetchWrapper", () => {
  it("parses a JSON body into the requested type", async () => {
    respond(JSON.stringify({ tunnels: [{ tunnel_name: "gre0" }] }));
    const data = await fetchWrapper<{ tunnels: Array<{ tunnel_name: string }> }>("http://host/x", {
      suppressLogs: true,
    });
    expect(data.tunnels[0].tunnel_name).toBe("gre0");
  });

  it("returns null for an empty body and for 204", async () => {
    respond("");
    expect(await fetchWrapper("http://host/x", { suppressLogs: true })).toBeNull();
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    expect(await fetchWrapper("http://host/x", { suppressLogs: true })).toBeNull();
  });

  it("throws with the status code and body text on an HTTP error", async () => {
    respond("nope", { status: 500, statusText: "Server Error" });
    await expect(fetchWrapper("http://host/x", { suppressLogs: true })).rejects.toThrow("500 nope");
  });
});
