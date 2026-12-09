import { useCallback, useEffect, useRef, useState } from "react";
import { getCounters, resetCounters, streamCounters } from "../api";
import { ERROR_COUNTERS } from "../types";
import type { CountersSnapshot } from "../types";

/** One point in the rolling series the sparklines draw. */
export interface CounterSample {
  t: number;
  /** Per-endpoint delta for this interval, summed over the error counters. */
  errorsByEndpoint: Record<string, number>;
  totalErrors: number;
}

const MAX_SAMPLES = 60;

/**
 * Subscribes to the counter stream and keeps a short rolling history.
 *
 * Falls back to polling if the stream endpoint is not available, so the
 * view still works against an agent that only implements GET /api/counters.
 */
export function useCounters(enabled: boolean) {
  const [snapshot, setSnapshot] = useState<CountersSnapshot | null>(null);
  const [series, setSeries] = useState<CounterSample[]>([]);
  const [error, setError] = useState<string | null>(null);
  // When the stream last delivered. The fallback polls whenever the stream
  // has gone quiet, which covers both "not implemented" and "died silently"
  // — an optimistic flag set at subscribe time would suppress the fallback
  // forever if the stream never produced anything.
  const lastStreamAt = useRef(0);

  const record = useCallback((snap: CountersSnapshot, fromStream = false) => {
    if (fromStream) lastStreamAt.current = Date.now();
    setSnapshot(snap);
    setError(null);
    setSeries((prev) => {
      const errorsByEndpoint: Record<string, number> = {};
      let total = 0;
      for (const dev of snap.devices) {
        const d = dev.deltas ?? {};
        const n = ERROR_COUNTERS.reduce((sum, k) => sum + (d[k] ?? 0), 0);
        errorsByEndpoint[dev.endpoint] = n;
        total += n;
      }
      const next = [...prev, { t: Date.now(), errorsByEndpoint, totalErrors: total }];
      return next.slice(-MAX_SAMPLES);
    });
  }, []);

  // Preferred path: the SSE stream owns the interval.
  useEffect(() => {
    if (!enabled) return;
    const stop = streamCounters((snap) => record(snap, true), setError);
    return () => stop();
  }, [enabled, record]);

  // Fallback: poll whenever the stream has not delivered recently. This
  // also covers an agent that implements GET /api/counters but not the
  // stream, where no error is ever raised.
  useEffect(() => {
    if (!enabled) return;
    const id = setInterval(() => {
      if (Date.now() - lastStreamAt.current < 3000) return;
      getCounters()
        .then((snap) => record(snap))
        .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    }, 2000);
    return () => clearInterval(id);
  }, [enabled, record]);

  const reset = useCallback(async () => {
    try {
      await resetCounters();
      setSeries([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  return { snapshot, series, error, reset };
}
