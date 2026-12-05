import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { useRoutes } from "./useRoutes";
import { fetchAggregatedRoutes, type AggregatedRoute, type ClientDaemonPair } from "../services/multiClientBgpApi";

vi.mock("../services/multiClientBgpApi", () => ({
  fetchAggregatedRoutes: vi.fn(),
}));

const mockedFetch = vi.mocked(fetchAggregatedRoutes);
const targets = [{ client: { id: "c1" }, daemon: { type: "gobgp" } }] as unknown as ClientDaemonPair[];
const emptyTargets: ClientDaemonPair[] = [];

describe("useRoutes", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
  });

  it("returns no routes and is not loading without targets", () => {
    const { result } = renderHook(() => useRoutes(emptyTargets));
    expect(result.current.routes).toEqual([]);
    expect(result.current.loading).toBe(false);
    expect(mockedFetch).not.toHaveBeenCalled();
  });

  it("auto-fetches routes for targets", async () => {
    const routes = [{ prefix: "10.0.0.0/24" }] as unknown as AggregatedRoute[];
    mockedFetch.mockResolvedValue(routes);
    const { result } = renderHook(() => useRoutes(targets));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.routes).toEqual(routes);
    expect(result.current.error).toBeNull();
  });

  it("reports the error message when the fetch fails", async () => {
    mockedFetch.mockRejectedValue(new Error("boom"));
    const { result } = renderHook(() => useRoutes(targets));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe("boom");
    expect(result.current.routes).toEqual([]);
  });
});
