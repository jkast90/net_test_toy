import { useCallback, useEffect, useRef, useState } from "react";
import { applyImpairment, runBench, runIncast } from "../api";
import type { BenchMode, BenchResult, ImpairRequestInput, IncastResult, RunState } from "../types";

/** A completed run plus the link condition it ran under. */
export interface Run extends BenchResult {
  impaired: boolean;
  /** Set when the run belongs to a preset, so results can be paired up. */
  label?: string;
}

/** What the UI is doing right now, for spinners and flow animation. */
export interface Activity {
  busy: boolean;
  /** Short description of the current step, e.g. "applying 1% loss". */
  step: string;
  senders: string[];
  receiver: string | null;
}

const IDLE: Activity = { busy: false, step: "", senders: [], receiver: null };

/**
 * Lab actions, shared by every surface that can trigger one.
 *
 * The topology diagram, the preset buttons and the Benchmarks tab all run
 * the same code here rather than each owning a copy: a benchmark triggered
 * by clicking a node has to behave exactly like one triggered from the
 * form, or the two drift.
 */
export function useLabActions(
  onFabricChanged: () => void | Promise<void>,
  onRunStateChange?: (state: RunState) => void,
) {
  const [activity, storeActivity] = useState<Activity>(IDLE);
  const setActivity = useCallback(
    (next: Activity) => {
      storeActivity(next);
      onRunStateChange?.({ running: next.busy, senders: next.senders, receiver: next.receiver });
    },
    [onRunStateChange],
  );
  const [runs, setRuns] = useState<Run[]>([]);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);

  // One controller spans every step until finish, including impairment requests.
  const signal = useCallback(() => {
    abortRef.current ??= new AbortController();
    abortRef.current.signal.throwIfAborted();
    return abortRef.current.signal;
  }, []);
  const cancel = useCallback(() => abortRef.current?.abort(), []);
  const reportError = useCallback((failure: unknown) => {
    if (failure instanceof Error && failure.name === "AbortError") return;
    setError(failure instanceof Error ? failure.message : String(failure));
  }, []);

  const bench = useCallback(
    async (opts: {
      mode: BenchMode;
      server: string;
      client: string;
      duration?: number;
      impaired: boolean;
      label?: string;
      onResult?: (run: Run) => void;
    }): Promise<Run> => {
      const current = signal();
      setActivity({
        busy: true,
        step: `${opts.mode} · ${opts.client} → ${opts.server}`,
        senders: [opts.client],
        receiver: opts.server,
      });
      setLines([]);
      let captured: Run | undefined;
      await runBench(
        { mode: opts.mode, server: opts.server, client: opts.client, duration: opts.duration ?? 5 },
        {
          onLine: (line) => setLines((prev) => [...prev, line]),
          onResult: (res) => {
            const run = { ...res, impaired: opts.impaired, label: opts.label };
            captured = run;
            setRuns((prev) => [run, ...prev].slice(0, 12));
            opts.onResult?.(run);
            if (res.err) throw new Error(res.err);
          },
          onError: (message) => {
            throw new Error(message);
          },
        },
        current,
      );
      current.throwIfAborted();
      if (!captured) throw new Error("Benchmark ended without a result");
      return captured;
    },
    [signal, setActivity],
  );

  const incast = useCallback(
    async (receiver: string, senders: string[], duration = 8): Promise<IncastResult> => {
      const current = signal();
      setActivity({ busy: true, step: `incast → ${receiver}`, senders, receiver });
      setLines([]);
      let captured: IncastResult | undefined;
      await runIncast(
        { receiver, duration },
        {
          onLine: (line) => setLines((prev) => [...prev, line]),
          onResult: (res) => {
            captured = res;
          },
          onError: (message) => {
            throw new Error(message);
          },
        },
        current,
      );
      current.throwIfAborted();
      if (!captured) throw new Error("Incast ended without a result");
      return captured;
    },
    [signal, setActivity],
  );

  const impair = useCallback(
    async (req: ImpairRequestInput, step: string) => {
      const current = signal();
      setActivity({ busy: true, step, senders: [], receiver: null });
      await applyImpairment(req, current);
      current.throwIfAborted();
      await onFabricChanged();
    },
    [signal, onFabricChanged, setActivity],
  );
  const finish = useCallback(() => {
    abortRef.current = null;
    setActivity(IDLE);
  }, [setActivity]);
  const clearError = useCallback(() => setError(null), []);
  return { activity, runs, lines, error, bench, incast, impair, cancel, finish, clearError, reportError };
}
