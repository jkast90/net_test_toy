import { afterEach, describe, expect, it, vi } from "vitest";
import { connectionService } from "./connectionService";

afterEach(() => vi.restoreAllMocks());

describe("connectionService.checkMultipleConnections", () => {
  it("reports each client as connected or errored with the failure message", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
      String(input).startsWith("http://up")
        ? new Response("{}", { status: 200 })
        : new Response("down", { status: 503, statusText: "Unavailable" }),
    );
    const results = await connectionService.checkMultipleConnections([
      { id: "a", baseUrl: "http://up" },
      { id: "b", baseUrl: "http://down" },
    ]);
    expect(results).toEqual([
      { id: "a", status: "connected" },
      { id: "b", status: "error", error: "503 down" },
    ]);
  });
});
