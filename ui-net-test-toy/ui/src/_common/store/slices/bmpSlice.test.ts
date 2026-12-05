import { describe, expect, it } from "vitest";
import reducer, { fetchMultiClientBMPData, setSelectedPeer } from "./bmpSlice";
import type { BMPData } from "../../services/bmp/types";

describe("bmp slice", () => {
  it("has an empty initial state", () => {
    const state = reducer(undefined, { type: "init" });
    expect(state).toMatchObject({ peers: [], clientData: {}, selectedPeer: null, serverStatus: "unknown" });
  });

  it("selects a peer", () => {
    expect(reducer(undefined, setSelectedPeer("10.0.0.1")).selectedPeer).toBe("10.0.0.1");
  });

  it("keeps per-client data and skips clients that failed", () => {
    const data: BMPData = {
      peers: [],
      routes: {},
      flowspec: { count: 0, rules: [] },
      stats: {
        total_peers: 0,
        active_peers: 0,
        total_routes: 0,
        total_prefixes: 0,
        messages_per_second: 0,
        last_update: "",
      },
      messages: [],
    };
    const state = reducer(
      undefined,
      fetchMultiClientBMPData.fulfilled({ "http://a": data, "http://b": new Error("down") }, "r", {
        clientUrls: ["http://a", "http://b"],
      }),
    );
    expect(Object.keys(state.clientData)).toEqual(["http://a"]);
  });
});
