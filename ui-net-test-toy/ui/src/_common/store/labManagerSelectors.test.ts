import { describe, expect, it } from "vitest";
import { store } from "./store";
import { setSelectedHostId } from "./labManagerSlice";
import { selectSelectedHostDaemons } from "./labManagerSelectors";

describe("labManager selectors", () => {
  it("returns no daemons while no host is selected", () => {
    expect(store.getState().labManager.selectedHostId).toBeNull();
    expect(selectSelectedHostDaemons(store.getState())).toEqual([]);
  });

  it("returns no daemons for a selected host without data", () => {
    store.dispatch(setSelectedHostId("host-1"));
    expect(selectSelectedHostDaemons(store.getState())).toEqual([]);
  });
});
