import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import RDMALab from "./App";
import { FabricView } from "./views/FabricView";
import { CountersView } from "./views/CountersView";
import { SweepChart } from "./components/SweepChart";
import { TuneView } from "./views/TuneView";
import * as api from "./api";
import type { BenchResult, Fabric } from "./types";
vi.mock("./api", async (original) => ({
  ...(await original<typeof api>()),
  getFabric: vi.fn(),
  runBench: vi.fn(),
  runSweep: vi.fn(),
  applyImpairment: vi.fn(),
  streamCounters: vi.fn(),
}));
const fabric: Fabric = {
  bridge: "rdma-br0",
  bridgeUp: true,
  subnet: "10.55.0.0/24",
  health: "up",
  collectedAt: "2026-12-08T00:00:00Z",
  warnings: [],
  modules: [],
  sysctls: [],
  endpoints: [..."ab"].map((letter, i) => ({
    name: `rdma-${letter}`,
    ip: `10.55.0.${i + 1}`,
    veth: `rxe-veth-${letter}`,
    rxeDev: `rxe_${letter}`,
    linkState: "ACTIVE",
    physicalState: "LINK_UP",
    portState: "PORT_ACTIVE",
    activeMtu: 1024,
    netdevUp: true,
    mtu: 1500,
    containerRunning: true,
    containerStatus: "Up",
    health: "up",
  })),
};
const result: BenchResult = {
  mode: "send",
  tool: "ib_send_bw",
  server: "rdma-a",
  client: "rdma-b",
  bwAvgGbps: 3,
  raw: "",
  durationMs: 5000,
  startedAt: "2026-12-08T00:00:00Z",
};
beforeEach(() => {
  localStorage.setItem("theme", "routeherald-dark");
});
afterEach(() => {
  cleanup();
  localStorage.removeItem("theme");
  vi.resetAllMocks();
});
it("keeps the baseline after visiting impairment and returning", async () => {
  vi.mocked(api.getFabric).mockResolvedValue(fabric);
  vi.mocked(api.runBench).mockImplementation(async (_req, handlers) => {
    handlers.onResult?.(result);
  });
  render(<RDMALab />);
  await waitFor(() => expect(screen.getByRole("tab", { name: "Benchmarks" })).toBeTruthy());
  await waitFor(() => expect(screen.getByText("SoftRoCE over veth")).toBeTruthy());
  fireEvent.click(screen.getByRole("tab", { name: "Benchmarks" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Run benchmark" })).toBeTruthy());
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Run benchmark" })));
  expect(screen.getByText("Run history")).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", { name: "Impairment" }));
  fireEvent.click(screen.getByRole("tab", { name: "Benchmarks" }));
  expect(screen.getByText("Run history")).toBeVisible();
});
it("cancelling the baseline never applies loss or starts a second benchmark", async () => {
  vi.mocked(api.applyImpairment).mockResolvedValue({ applied: ["rdma-a", "rdma-b"] });
  vi.mocked(api.runBench).mockImplementation(
    (_req, _handlers, signal) =>
      new Promise((_resolve, reject) => {
        signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
      }),
  );
  render(<FabricView fabric={fabric} onChanged={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: /1% loss/ }));
  await waitFor(() => expect(api.runBench).toHaveBeenCalledTimes(1));
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Cancel" })));
  expect(api.applyImpairment).toHaveBeenCalledTimes(1);
  expect(vi.mocked(api.applyImpairment).mock.calls[0][0]).toEqual({ kind: "clear" });
  expect(api.runBench).toHaveBeenCalledTimes(1);
});
it("shows sweep progress and failed points without inventing throughput", async () => {
  vi.mocked(api.runSweep).mockImplementation(async (_req, handlers) => {
    handlers.onPoint?.({ value: 1, gbPerSec: 4 });
    handlers.onPoint?.({ value: 2, gbPerSec: 0, err: "cannot open RDMA device" });
  });
  render(<TuneView fabric={fabric} />);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Run sweep" })));
  expect(screen.getByText("cannot open RDMA device")).toBeTruthy();
  expect(screen.queryByText("0.00 Gb/s")).toBeNull();
  expect(screen.getByText(/1: 4.00 Gb\/s/)).toBeTruthy();
  expect(screen.getByRole("img").querySelectorAll("circle")).toHaveLength(1);
});

it.each(["fabric", "tune"] as const)("pauses fabric polling during %s experiments", async (view) => {
  vi.useFakeTimers();
  try {
    vi.mocked(api.getFabric).mockResolvedValue(fabric);
    vi.mocked(api.applyImpairment).mockResolvedValue({ applied: ["rdma-a", "rdma-b"] });
    vi.mocked(api.runBench).mockImplementation(
      (_req, _handlers, signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
        }),
    );
    vi.mocked(api.runSweep).mockImplementation(
      (_req, _handlers, signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
        }),
    );
    render(<RDMALab />);
    await act(async () => vi.advanceTimersByTimeAsync(0));
    if (view === "tune") fireEvent.click(screen.getByRole("tab", { name: "Tuning" }));
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: view === "tune" ? "Run sweep" : "Clean vs 1% loss" })),
    );
    const reads = vi.mocked(api.getFabric).mock.calls.length;
    await act(async () => vi.advanceTimersByTimeAsync(15000));
    expect(api.getFabric).toHaveBeenCalledTimes(reads);
    expect(screen.getByRole("button", { name: "Experiment running — show controls" })).toBeTruthy();
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Cancel" })));
    await act(async () => vi.advanceTimersByTimeAsync(5000));
    expect(vi.mocked(api.getFabric).mock.calls.length).toBeGreaterThan(reads);
  } finally {
    vi.useRealTimers();
  }
});

it("renders missing-device counter responses without claiming clean counters", () => {
  vi.mocked(api.streamCounters).mockImplementation((onSnapshot) => {
    onSnapshot(
      JSON.parse(
        '{"devices":[{"endpoint":"rdma-a","device":"rxe_a","present":false,"counters":null,"errorsMoved":false}],"collectedAt":"2026-12-08T00:00:00Z"}',
      ),
    );
    return () => {};
  });
  render(<CountersView fabric={fabric} />);
  expect(screen.getByText("Device counters unavailable.")).toBeTruthy();
  expect(screen.getByText("counters unavailable")).toBeTruthy();
  expect(screen.queryByText("clean")).toBeNull();
});
it("renders an entirely failed sweep with finite coordinates and no data points", () => {
  const { container } = render(
    <SweepChart
      points={[
        { value: 1, gbPerSec: 0, err: "failed" },
        { value: 2, gbPerSec: 0, err: "failed" },
      ]}
      fmtX={String}
      unitX="bytes"
    />,
  );
  expect(container.innerHTML).not.toMatch(/NaN|Infinity/);
  expect(container.querySelectorAll("circle")).toHaveLength(0);
});
it.each([1, 2])("retains a failed comparison result from phase %i without continuing", async (failedPhase) => {
  vi.mocked(api.applyImpairment).mockResolvedValue({ applied: ["rdma-a", "rdma-b"] });
  let phase = 0;
  vi.mocked(api.runBench).mockImplementation(async (_req, handlers) => {
    phase++;
    handlers.onResult?.({ ...result, err: phase === failedPhase ? "queue pair failed" : undefined });
  });
  render(<FabricView fabric={fabric} onChanged={() => {}} />);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: /1% loss/ })));
  expect(screen.getAllByText("queue pair failed").length).toBeGreaterThan(1);
  expect(screen.getAllByText("failed").length).toBeGreaterThan(0);
  expect(api.runBench).toHaveBeenCalledTimes(failedPhase);
  expect(api.applyImpairment).toHaveBeenCalledTimes(failedPhase);
});
