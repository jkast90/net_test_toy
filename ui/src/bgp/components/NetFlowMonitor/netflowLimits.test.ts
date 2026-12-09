import { afterEach, describe, expect, it } from "vitest";
import { act, renderHook } from "@testing-library/react";
import {
  DEFAULT_FLOWS_LIMIT,
  DEFAULT_LIMIT,
  FLOWS_LIMIT_STORAGE_KEY,
  TALKERS_LIMIT_STORAGE_KEY,
  useRecentFlowsLimit,
  useTopTalkersLimit,
} from "./netflowLimits";

describe("netflow limit hooks", () => {
  afterEach(() => localStorage.clear());

  it("fall back to the defaults", () => {
    expect(renderHook(() => useTopTalkersLimit()).result.current).toBe(DEFAULT_LIMIT);
    expect(renderHook(() => useRecentFlowsLimit()).result.current).toBe(DEFAULT_FLOWS_LIMIT);
  });

  it("read the stored value and follow storage events", () => {
    localStorage.setItem(TALKERS_LIMIT_STORAGE_KEY, "25");
    const { result } = renderHook(() => useTopTalkersLimit());
    expect(result.current).toBe(25);

    act(() => {
      localStorage.setItem(TALKERS_LIMIT_STORAGE_KEY, "40");
      window.dispatchEvent(new StorageEvent("storage"));
    });
    expect(result.current).toBe(40);
    expect(localStorage.getItem(FLOWS_LIMIT_STORAGE_KEY)).toBeNull();
  });
});
