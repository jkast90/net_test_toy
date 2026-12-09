import { describe, expect, it } from "vitest";
import reducer, { syncLocalDaemons } from "./connectionSlice";

const daemon = (name: string, daemon_type: string) => ({
  name,
  daemon_type,
  status: "running",
  baseUrl: `http://cm:5010/proxy/${name}`,
});

describe("connectionSlice syncLocalDaemons", () => {
  it("makes one client per daemon, reached through the manager's proxy", () => {
    const state = reducer(undefined, syncLocalDaemons([daemon("frr1", "frr"), daemon("gobgp1", "gobgp")]));
    const local = state.clients.filter((c) => c.isLocal);
    expect(local.map((c) => [c.id, c.baseUrl])).toEqual([
      ["local-frr1", "http://cm:5010/proxy/frr1"],
      ["local-gobgp1", "http://cm:5010/proxy/gobgp1"],
    ]);
    expect(local[0]?.daemons.filter((d) => d.enabled).map((d) => d.type)).toEqual(["frr"]);
  });

  it("drops the clients of daemons that are gone", () => {
    const first = reducer(undefined, syncLocalDaemons([daemon("frr1", "frr"), daemon("frr2", "frr")]));
    const second = reducer(first, syncLocalDaemons([daemon("frr2", "frr")]));
    expect(second.clients.filter((c) => c.isLocal).map((c) => c.id)).toEqual(["local-frr2"]);
  });
});
