import { useCallback, useEffect, useRef, useState } from "react";
import { disableCongestion, enableCongestion, getCongestion } from "../api";
import type { CongestionState } from "../types";

/** One point of the marked-packets series the chart draws. */
export interface MarkSample {
  t: number;
  total: number;
  /** Change since the previous sample — what actually reads as activity. */
  delta: number;
}

const MAX_SAMPLES = 60;

/**
 * Polls ECN state and keeps a short history of the marked counter.
 *
 * The cumulative total is uninformative on its own; the delta is what
 * shows congestion happening right now, which is why both are kept.
 */
export function useCongestion(enabled: boolean, intervalMs = 2000) {
  const [state, setState] = useState<CongestionState | null>(null);
  const [series, setSeries] = useState<MarkSample[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const lastTotal = useRef<number | null>(null);

  const record = useCallback((s: CongestionState) => {
    setState(s);
    setError(null);
    setSeries((prev) => {
      const prevTotal = lastTotal.current;
      lastTotal.current = s.markedTotal;
      // A reset (disable/enable) makes the total drop; treat that as a
      // fresh start rather than a negative delta.
      const delta = prevTotal === null || s.markedTotal < prevTotal ? 0 : s.markedTotal - prevTotal;
      return [...prev, { t: Date.now(), total: s.markedTotal, delta }].slice(-MAX_SAMPLES);
    });
  }, []);

  const refresh = useCallback(async () => {
    try {
      record(await getCongestion());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [record]);

  useEffect(() => {
    if (!enabled) return;
    const initial = setTimeout(() => void refresh(), 0);
    const id = setInterval(() => void refresh(), intervalMs);
    return () => {
      clearTimeout(initial);
      clearInterval(id);
    };
  }, [enabled, refresh, intervalMs]);

  const enable = useCallback(
    async (rate?: string) => {
      setBusy(true);
      setError(null);
      try {
        lastTotal.current = null;
        setSeries([]);
        record(await enableCongestion(rate ? { rate } : {}));
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(false);
      }
    },
    [record],
  );

  const disable = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      record(await disableCongestion());
      setSeries([]);
      lastTotal.current = null;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [record]);

  return { state, series, error, busy, enable, disable, refresh };
}
