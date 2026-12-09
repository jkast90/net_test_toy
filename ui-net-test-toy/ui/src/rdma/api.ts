// Client for the lab agent. Plain fetch + EventSource-style SSE parsing;
// the API is small enough that a data-fetching library would be overhead.

import type {
  Fabric,
  BenchRequestInput,
  BenchResult,
  IncastResult,
  ImpairRequestInput,
  CountersSnapshot,
  LoadState,
  QueuePair,
  SweepResult,
  SweepPoint,
  TuneKnob,
  CongestionState,
  CongestionRequestInput,
  RouterState,
} from "./types";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.text();
    let msg = body;
    try {
      msg = (JSON.parse(body) as { error?: string }).error ?? body;
    } catch {
      // Not JSON — the raw body is the best message available.
    }
    throw new Error(msg || `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export async function getFabric(signal?: AbortSignal): Promise<Fabric> {
  return jsonOrThrow<Fabric>(await fetch("/api/rdma/fabric", { signal }));
}

export async function applyImpairment(req: ImpairRequestInput, signal?: AbortSignal): Promise<{ applied: string[] }> {
  return jsonOrThrow(
    await fetch("/api/rdma/impair", {
      signal,
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    }),
  );
}

/** Events emitted while a run is in flight. */
export interface RunHandlers<T> {
  onLine?: (line: string) => void;
  onPoint?: (point: SweepPoint) => void;
  onResult?: (result: T) => void;
  onError?: (err: string) => void;
}

/**
 * POSTs to an SSE endpoint and dispatches its events.
 *
 * EventSource cannot issue a POST, so the stream is read from the fetch
 * body and framed by hand. Returns when the stream ends; abort via signal.
 */
async function postStream<T>(
  url: string,
  body: unknown,
  handlers: RunHandlers<T>,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });

  // Errors before the stream starts (e.g. 409 while a run is in flight)
  // come back as ordinary JSON rather than as events.
  if (!res.ok) {
    const text = await res.text();
    let msg = text;
    try {
      msg = (JSON.parse(text) as { error?: string }).error ?? text;
    } catch {
      /* raw body */
    }
    handlers.onError?.(msg || `${res.status} ${res.statusText}`);
    return;
  }
  if (!res.body) {
    handlers.onError?.("response had no body");
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });

    // SSE frames are separated by a blank line.
    let sep: number;
    while ((sep = buf.indexOf("\n\n")) !== -1) {
      const frame = buf.slice(0, sep);
      buf = buf.slice(sep + 2);
      dispatch(frame, handlers);
    }
  }
}

function dispatch<T>(frame: string, handlers: RunHandlers<T>): void {
  let event = "message";
  const dataParts: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataParts.push(line.slice(5).trim());
  }
  if (dataParts.length === 0) return;

  let payload: unknown;
  try {
    payload = JSON.parse(dataParts.join("\n"));
  } catch {
    return;
  }

  switch (event) {
    case "line":
      handlers.onLine?.((payload as { line: string }).line);
      break;
    case "point":
      handlers.onPoint?.(payload as SweepPoint);
      break;
    case "result":
      handlers.onResult?.(payload as T);
      break;
    case "error":
      handlers.onError?.((payload as { error: string }).error);
      break;
    // 'start' carries no information the caller does not already have.
  }
}

export function runBench(
  req: BenchRequestInput,
  handlers: RunHandlers<BenchResult>,
  signal?: AbortSignal,
): Promise<void> {
  return postStream("/api/rdma/bench", req, handlers, signal);
}

export function runIncast(
  req: { receiver?: string; duration?: number },
  handlers: RunHandlers<IncastResult>,
  signal?: AbortSignal,
): Promise<void> {
  return postStream("/api/rdma/incast", req, handlers, signal);
}

/* ── Counters ────────────────────────────────────────────────────────── */

export async function getCounters(signal?: AbortSignal): Promise<CountersSnapshot> {
  return jsonOrThrow<CountersSnapshot>(await fetch("/api/rdma/counters", { signal }));
}

export async function resetCounters(): Promise<void> {
  await jsonOrThrow(await fetch("/api/rdma/counters/reset", { method: "POST" }));
}

/**
 * Subscribes to the counters stream.
 *
 * This one is a plain GET, so EventSource handles it — including
 * reconnection, which matters because the stream outlives any single
 * benchmark. Returns an unsubscribe function.
 */
export function streamCounters(
  onSnapshot: (snap: CountersSnapshot) => void,
  onError?: (err: string) => void,
): () => void {
  const es = new EventSource("/api/rdma/counters/stream");

  const handle = (ev: MessageEvent) => {
    try {
      onSnapshot(JSON.parse(ev.data) as CountersSnapshot);
    } catch {
      // A malformed frame is not worth tearing the stream down for.
    }
  };

  // The agent names the event 'counters' (see handlers_lab.go). A named
  // SSE event does not trigger onmessage, so it must be listened for by
  // name; onmessage covers an unnamed frame.
  es.addEventListener("counters", handle as EventListener);
  es.addEventListener("snapshot", handle as EventListener);
  es.onmessage = handle;
  es.onerror = () => {
    // EventSource reconnects on its own; only report once it has given up.
    if (es.readyState === EventSource.CLOSED) onError?.("counter stream closed");
  };

  return () => es.close();
}

/* ── Continuous load ─────────────────────────────────────────────────── */

export async function getLoad(signal?: AbortSignal): Promise<LoadState> {
  return jsonOrThrow<LoadState>(await fetch("/api/rdma/load", { signal }));
}

export async function startLoad(req: { topology: string; mode: string }): Promise<LoadState> {
  return jsonOrThrow<LoadState>(
    await fetch("/api/rdma/load/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    }),
  );
}

export async function stopLoad(): Promise<LoadState> {
  return jsonOrThrow<LoadState>(await fetch("/api/rdma/load/stop", { method: "POST" }));
}

/* ── Queue pairs and chaos ───────────────────────────────────────────── */

export async function getQueuePairs(signal?: AbortSignal): Promise<QueuePair[]> {
  return jsonOrThrow<QueuePair[]>(await fetch("/api/rdma/qp", { signal }));
}

export async function runChaos(action: string, endpoint?: string): Promise<void> {
  await jsonOrThrow(
    await fetch("/api/rdma/chaos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, endpoint }),
    }),
  );
}

/* ── Tuning sweeps ───────────────────────────────────────────────────── */

/** A sweep is several benchmarks, so it streams per-point progress. */
export function runSweep(
  req: { knob: TuneKnob; server?: string; client?: string },
  handlers: RunHandlers<SweepResult>,
  signal?: AbortSignal,
): Promise<void> {
  return postStream("/api/rdma/tune", req, handlers, signal);
}

/* ── Congestion signalling (ECN) ─────────────────────────────────────── */

export async function getCongestion(signal?: AbortSignal): Promise<CongestionState> {
  return jsonOrThrow<CongestionState>(await fetch("/api/rdma/congestion", { signal }));
}

export async function enableCongestion(req: CongestionRequestInput = {}): Promise<CongestionState> {
  return jsonOrThrow<CongestionState>(
    await fetch("/api/rdma/congestion/enable", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    }),
  );
}

export async function disableCongestion(): Promise<CongestionState> {
  return jsonOrThrow<CongestionState>(await fetch("/api/rdma/congestion/disable", { method: "POST" }));
}

/* ── Routed topology (Arista cEOS) ───────────────────────────────────── */

/**
 * The routed lab is a separate topology from the flat bridge, so this can
 * report "not imported" or "not running" while /api/fabric is perfectly
 * healthy. The two are alternatives, not layers of one thing.
 */
export async function getRouter(signal?: AbortSignal): Promise<RouterState> {
  return jsonOrThrow<RouterState>(await fetch("/api/rdma/router", { signal }));
}
