import { useCallback, useEffect, useRef, useState } from "react";
import { getRouter } from "../api";
import type { RouterState } from "../types";

/** Traffic seen since the view opened, so counters read as movement. */
export interface RouterDelta {
  /** Per-interface octets forwarded since the first sample. */
  octets: Record<string, number>;
  packets: Record<string, number>;
}

/**
 * Polls cEOS state.
 *
 * The counters are cumulative over the switch's life, so a baseline is
 * taken on first sample: what makes the router believable is watching the
 * numbers move while a benchmark runs, not their absolute value.
 */
export function useRouter(enabled: boolean, intervalMs = 3000) {
  const [state, setState] = useState<RouterState | null>(null);
  const [delta, setDelta] = useState<RouterDelta>({ octets: {}, packets: {} });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const baseline = useRef<Record<string, { octets: number; packets: number }> | null>(null);

  const refresh = useCallback(async () => {
    try {
      const s = await getRouter();
      setState(s);
      setError(null);

      const ifs = s.interfaces ?? [];
      // Total forwarded is in + out: a router's job is both directions,
      // and showing only one halves the number for no reason.
      const now: Record<string, { octets: number; packets: number }> = {};
      for (const i of ifs) {
        now[i.name] = {
          octets: i.inOctets + i.outOctets,
          packets: i.inUcastPkts + i.outUcastPkts,
        };
      }
      if (!baseline.current && ifs.length > 0) baseline.current = now;

      const base = baseline.current ?? {};
      const octets: Record<string, number> = {};
      const packets: Record<string, number> = {};
      for (const [name, v] of Object.entries(now)) {
        const b = base[name];
        // A restart resets the counters; treat a drop as a new baseline
        // rather than reporting a negative delta.
        if (!b || v.octets < b.octets) {
          baseline.current = { ...(baseline.current ?? {}), [name]: v };
          octets[name] = 0;
          packets[name] = 0;
        } else {
          octets[name] = v.octets - b.octets;
          packets[name] = v.packets - b.packets;
        }
      }
      setDelta({ octets, packets });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    const initial = setTimeout(() => void refresh(), 0);
    const id = setInterval(() => void refresh(), intervalMs);
    return () => {
      clearTimeout(initial);
      clearInterval(id);
    };
  }, [enabled, refresh, intervalMs]);

  const resetBaseline = useCallback(() => {
    baseline.current = null;
    setDelta({ octets: {}, packets: {} });
  }, []);

  return { state, delta, error, loading, refresh, resetBaseline };
}
