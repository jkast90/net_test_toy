import { useCallback, useEffect, useRef, useState } from "react";
import { runBench, runIncast } from "../api";
import { Banner, Field, Panel, Spinner, Tile } from "../components/ui";
import { BENCH_MODES, isLatencyMode } from "../types";
import type { BenchMode, BenchResult, Fabric, IncastResult } from "../types";
import { RunChart } from "../components/RunChart";

/**
 * A completed run plus the fabric condition it ran under. perftest output
 * says nothing about impairment, so it is captured here at run time — this
 * is what makes a clean-vs-impaired comparison possible.
 */
export interface Run extends BenchResult {
  impaired: boolean;
}

interface Props {
  fabric: Fabric;
  /** Lets the parent pause fabric polling and animate the topology. */
  onRunStateChange: (state: { running: boolean; senders: string[]; receiver: string | null }) => void;
}

/**
 * Benchmark runner. Bandwidth and latency runs share one form because they
 * differ only in which columns perftest reports; incast gets its own control
 * since it involves every endpoint at once rather than a pair.
 */
export function BenchView({ fabric, onRunStateChange }: Props) {
  const eps = fabric.endpoints;
  const [mode, setMode] = useState<BenchMode>("send");
  const [server, setServer] = useState("");
  const [client, setClient] = useState("");
  const [duration, setDuration] = useState(5);
  const [msgSize, setMsgSize] = useState(0);

  const [running, setRunning] = useState<"bench" | "incast" | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<Run[]>([]);
  const [incast, setIncast] = useState<IncastResult | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);
  const consoleRef = useRef<HTMLDivElement>(null);

  const srv = server || eps[0]?.name || "";
  const cli = client || eps[1]?.name || "";

  // Keep the console pinned to the newest line while a run streams.
  useEffect(() => {
    const el = consoleRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines]);

  const notify = useCallback(
    (running: boolean, senders: string[], receiver: string | null) => {
      onRunStateChange({ running, senders, receiver });
    },
    [onRunStateChange],
  );

  const start = useCallback(async () => {
    if (running) return;
    setRunning("bench");
    setLines([]);
    setError(null);
    notify(true, [cli], srv);

    // Read the condition before the run rather than after: clearing
    // impairment mid-run would otherwise relabel a run retroactively.
    const impairedNow = eps.some((e) => e.impairment);

    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await runBench(
        { mode, server: srv, client: cli, duration, msgSize: msgSize || undefined },
        {
          onLine: (line) => setLines((prev) => [...prev, line]),
          onResult: (res) => setHistory((prev) => [{ ...res, impaired: impairedNow }, ...prev].slice(0, 12)),
          onError: setError,
        },
        ac.signal,
      );
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setRunning(null);
      notify(false, [], null);
    }
  }, [running, mode, srv, cli, duration, msgSize, notify, eps]);

  const startIncast = useCallback(async () => {
    if (running) return;
    setRunning("incast");
    setLines([]);
    setError(null);
    setIncast(null);
    notify(
      true,
      eps.filter((e) => e.name !== srv).map((e) => e.name),
      srv,
    );

    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await runIncast(
        { receiver: srv, duration },
        {
          onLine: (line) => setLines((prev) => [...prev, line]),
          onResult: setIncast,
          onError: setError,
        },
        ac.signal,
      );
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setRunning(null);
      notify(false, [], null);
    }
  }, [running, srv, duration, eps, notify]);

  const cancel = useCallback(() => abortRef.current?.abort(), []);

  const latest = history[0];
  const modeInfo = BENCH_MODES.find((m) => m.value === mode);

  return (
    <>
      <Panel
        title="Run a benchmark"
        note={modeInfo?.hint}
        actions={
          running ? (
            <div className="row">
              <Spinner />
              <button className="btn btn-danger" onClick={cancel}>
                Cancel
              </button>
            </div>
          ) : (
            <div className="row">
              <button className="btn" onClick={startIncast} disabled={eps.length < 2}>
                Run incast
              </button>
              <button className="btn btn-primary" onClick={start} disabled={eps.length < 2}>
                Run benchmark
              </button>
            </div>
          )
        }
      >
        <div className="toolbar">
          <Field label="Mode">
            <select
              className="select"
              value={mode}
              disabled={!!running}
              onChange={(e) => setMode(e.target.value as BenchMode)}
            >
              {BENCH_MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Server (receiver)">
            <select className="select" value={srv} disabled={!!running} onChange={(e) => setServer(e.target.value)}>
              {eps.map((e) => (
                <option key={e.name} value={e.name}>
                  {e.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Client (sender)">
            <select className="select" value={cli} disabled={!!running} onChange={(e) => setClient(e.target.value)}>
              {eps.map((e) => (
                <option key={e.name} value={e.name}>
                  {e.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Duration (s)">
            <input
              className="input"
              type="number"
              min={1}
              max={120}
              value={duration}
              disabled={!!running}
              onChange={(e) => setDuration(Math.max(1, Number(e.target.value) || 1))}
            />
          </Field>
          <Field label="Msg size (B)">
            <input
              className="input"
              type="number"
              min={0}
              value={msgSize}
              disabled={!!running}
              placeholder="default"
              onChange={(e) => setMsgSize(Math.max(0, Number(e.target.value) || 0))}
            />
          </Field>
        </div>

        {srv === cli && (
          <div style={{ marginTop: 12 }}>
            <Banner kind="warning">Server and client must be different endpoints.</Banner>
          </div>
        )}
        {error && (
          <div style={{ marginTop: 12 }}>
            <Banner kind="error">{error}</Banner>
          </div>
        )}
      </Panel>

      {latest && !incast && <ResultTiles result={latest} />}
      {incast && <IncastTiles result={incast} />}

      <Panel title="Output">
        <div className="console" ref={consoleRef}>
          {lines.join("\n")}
        </div>
      </Panel>

      {history.length > 0 && (
        <Panel title="Run history" note="Most recent first. Re-run after applying impairment to compare.">
          <RunChart runs={history} />
          <table className="table" style={{ marginTop: 14 }}>
            <thead>
              <tr>
                <th>Mode</th>
                <th>Path</th>
                <th>Link</th>
                <th className="num">Size</th>
                <th className="num">Result</th>
                <th className="num">Iterations</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {history.map((r, i) => (
                <tr key={`${r.startedAt}-${i}`}>
                  <td className="mono">{r.mode}</td>
                  <td className="mono small">
                    {r.client} → {r.server}
                  </td>
                  <td className="small">
                    {r.impaired ? (
                      <span style={{ color: "var(--degraded)" }}>impaired</span>
                    ) : (
                      <span className="muted">clean</span>
                    )}
                  </td>
                  <td className="num">{r.msgBytes ?? "—"}</td>
                  <td className="num tabular" style={{ fontWeight: 600, color: r.err ? "var(--down)" : undefined }}>
                    {summarize(r)}
                  </td>
                  <td className="num">{r.iterations?.toLocaleString() ?? "—"}</td>
                  <td className="small muted">{new Date(r.startedAt).toLocaleTimeString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
    </>
  );
}

function ResultTiles({ result }: { result: BenchResult }) {
  const lat = isLatencyMode(result.mode);

  // A failed run has no numbers worth showing: four em-dashes read as
  // "zero throughput" when the truth is that the run never happened.
  // Show what went wrong instead, and what it usually means.
  if (result.err || !hasNumbers(result)) {
    return (
      <Panel title={`Run failed · ${result.tool}`} note={`${result.client} → ${result.server}`}>
        <Banner kind="error">{result.err || "perftest produced no result"}</Banner>
        {diagnose(result) && (
          <p className="small" style={{ marginTop: 10, color: "var(--text-secondary)" }}>
            {diagnose(result)}
          </p>
        )}
      </Panel>
    );
  }

  return (
    <Panel title={`Result · ${result.tool}`} note={`${result.client} → ${result.server}`}>
      <div className="grid">
        {lat ? (
          <>
            <Tile label="Typical" value={fmt(result.latTypicalUs, "µs")} />
            <Tile label="Min" value={fmt(result.latMinUs, "µs")} />
            <Tile label="Max" value={fmt(result.latMaxUs, "µs")} />
            <Tile label="P99" value={fmt(result.latP99Us, "µs")} />
          </>
        ) : (
          <>
            <Tile label="Average bandwidth" value={fmt(result.bwAvgGbps, "Gb/s")} tone="up" />
            <Tile label="Peak bandwidth" value={fmt(result.bwPeakGbps, "Gb/s")} />
            <Tile label="Message rate" value={fmt(result.msgRateMpps, "Mpps")} />
            <Tile label="Message size" value={result.msgBytes ? `${result.msgBytes} B` : "—"} />
          </>
        )}
      </div>
    </Panel>
  );
}

function IncastTiles({ result }: { result: IncastResult }) {
  return (
    <Panel
      title="Incast result"
      note={
        <>
          {result.senders.length} senders → <strong>{result.receiver}</strong>. Compare the per-sender numbers against a
          single point-to-point run: the aggregate is what the receiver can absorb, split among senders.
        </>
      }
    >
      <div className="grid" style={{ marginBottom: 14 }}>
        <Tile label="Aggregate" value={fmt(result.totalGbps, "Gb/s")} tone="up" />
        <Tile label="Senders" value={result.senders.length} />
        <Tile label="Duration" value={`${result.duration}s`} />
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>Sender</th>
            <th className="num">Bandwidth</th>
            <th className="num">Msg rate</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {result.senders.map((s) => (
            <tr key={s.name}>
              <td className="mono">{s.name}</td>
              <td className="num tabular">{fmt(s.bwGbps, "Gb/s")}</td>
              <td className="num tabular">{fmt(s.msgRateMpps, "Mpps")}</td>
              <td className="small">{s.err ? <span style={{ color: "var(--down)" }}>{s.err}</span> : "ok"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

/** True when a run produced at least one real measurement. */
function hasNumbers(r: BenchResult): boolean {
  return Boolean(r.bwAvgGbps || r.bwPeakGbps || r.latTypicalUs || r.latMinUs);
}

/**
 * Turn perftest's terse failure text into the likely cause.
 *
 * These are the failures this lab actually produces, so naming them saves
 * a trip to the VM to work out what "status 12" or a socket error means.
 */
function diagnose(r: BenchResult): string | null {
  const hay = `${r.err ?? ""}\n${r.raw}`;
  if (/Couldn't connect|Unable to init the socket/i.test(hay)) {
    return (
      `The client could not reach ${r.server} on the out-of-band TCP port. ` +
      "Usually the server side exited before the client connected, or a stale " +
      "perftest process is still holding the port."
    );
  }
  if (/status 12|retry exceeded/i.test(hay)) {
    return (
      "Completion status 12 — retry exceeded. The RC queue pair gave up " +
      "retransmitting. This is the cliff impairment produces: RDMA assumes a " +
      "lossless fabric, which is why real RoCE deployments run PFC."
    );
  }
  if (/Failed to open|cannot open/i.test(hay)) {
    return (
      "The device could not be opened from inside the container — the " +
      "device-cgroup rules or /dev/infiniband bind mount are likely wrong."
    );
  }
  if (/Unable to find|No such device/i.test(hay)) {
    return "The rxe device is missing. Re-create the lab with `sudo rdma-lab-up`.";
  }
  return null;
}

function fmt(v: number | undefined, unit: string): string {
  if (v === undefined || v === 0 || Number.isNaN(v)) return "—";
  const digits = v < 10 ? 2 : v < 100 ? 1 : 0;
  return `${v.toFixed(digits)} ${unit}`;
}

function summarize(r: BenchResult): string {
  if (r.err) return "error";
  return isLatencyMode(r.mode) ? fmt(r.latTypicalUs, "µs") : fmt(r.bwAvgGbps, "Gb/s");
}
