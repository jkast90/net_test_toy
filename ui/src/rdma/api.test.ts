import { ReadableStream } from "node:stream/web";
import { afterEach, expect, it, vi } from "vitest";
import { applyImpairment, getFabric, runBench } from "./api";

afterEach(() => vi.unstubAllGlobals());

it("uses the namespaced same-origin API for reads and writes", async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", fetcher);
  await getFabric();
  expect(fetcher).toHaveBeenCalledWith("/api/rdma/fabric", { signal: undefined });
  fetcher.mockResolvedValue(new Response('{"applied":["rdma-a"]}'));
  await applyImpairment({ kind: "loss", lossPct: 1, endpoint: "rdma-a" });
  expect(fetcher).toHaveBeenLastCalledWith("/api/rdma/impair", expect.objectContaining({ method: "POST" }));
});

it("preserves fragmented benchmark SSE output and results", async () => {
  const encoder = new TextEncoder();
  const payload = 'event: line\ndata: {"line":"starting"}\n\nevent: result\ndata: {"bwAvgGbps":3.2}\n\n';
  const stream = new ReadableStream({
    start(controller) {
      for (const part of [payload.slice(0, 14), payload.slice(14, 49), payload.slice(49)]) {
        controller.enqueue(encoder.encode(part));
      }
      controller.close();
    },
  });
  const fetcher = vi.fn().mockResolvedValue({ ok: true, body: stream });
  vi.stubGlobal("fetch", fetcher);
  const onLine = vi.fn();
  const onResult = vi.fn();
  await runBench({ mode: "write" }, { onLine, onResult });
  expect(fetcher).toHaveBeenCalledWith("/api/rdma/bench", expect.objectContaining({ method: "POST" }));
  expect(onLine).toHaveBeenCalledWith("starting");
  expect(onResult).toHaveBeenCalledWith({ bwAvgGbps: 3.2 });
});

it("surfaces agent errors without fabricating a result", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"error":"RDMA unavailable"}', { status: 503 })));
  await expect(getFabric()).rejects.toThrow("RDMA unavailable");
});

it("delivers tuning point events before the final result", async () => {
  const { runSweep } = await import("./api");
  const point = { value: 2, gbPerSec: 0, err: "device unavailable" };
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(
        new TextEncoder().encode(
          `event: point\ndata: ${JSON.stringify(point)}\n\nevent: result\ndata: {"points":[]}\n\n`,
        ),
      );
      controller.close();
    },
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, body: stream }));
  const events: string[] = [];
  await runSweep(
    { knob: "qp" },
    {
      onPoint: (actual) => {
        expect(actual).toEqual(point);
        events.push("point");
      },
      onResult: () => events.push("result"),
    },
  );
  expect(events).toEqual(["point", "result"]);
});
