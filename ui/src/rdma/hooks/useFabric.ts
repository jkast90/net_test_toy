import { useCallback, useEffect, useRef, useState } from "react";
import { getFabric } from "../api";
import type { Fabric } from "../types";

/**
 * Polls the agent for fabric state.
 *
 * Polling pauses while a benchmark runs: every collection shells into all
 * four containers for ibv_devinfo, which would contend with the run being
 * measured and skew the numbers.
 */
export function useFabric(intervalMs = 5000, paused = false) {
  const [fabric, setFabric] = useState<Fabric | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const inflight = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    inflight.current?.abort();
    const ac = new AbortController();
    inflight.current = ac;
    try {
      const f = await getFabric(ac.signal);
      setFabric(f);
      setError(null);
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (!ac.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const initial = setTimeout(() => void refresh(), 0);
    return () => {
      clearTimeout(initial);
      inflight.current?.abort();
    };
  }, [refresh]);

  useEffect(() => {
    if (paused) {
      inflight.current?.abort();
      return;
    }
    const id = setInterval(() => {
      void refresh();
    }, intervalMs);
    return () => clearInterval(id);
  }, [refresh, intervalMs, paused]);

  return { fabric, error, loading, refresh };
}
