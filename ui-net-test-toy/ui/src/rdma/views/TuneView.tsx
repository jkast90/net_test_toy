import { useCallback, useEffect, useRef, useState } from "react";
import { runSweep } from "../api";
import { SweepChart } from "../components/SweepChart";
import { Banner, Field, Panel, Spinner } from "../components/ui";
import { TUNE_KNOBS } from "../types";
import type { Fabric, SweepResult, TuneKnob, RunState } from "../types";

/**
 * Tuning sweeps.
 *
 * Each knob has a visible knee, and the knee is the lesson — it explains
 * why production RDMA configs look the way they do. A sweep is several
 * benchmarks back to back, so it streams progress rather than blocking.
 */
export function TuneView({
  fabric,
  onRunStateChange,
}: {
  fabric: Fabric;
  onRunStateChange?: (state: RunState) => void;
}) {
  const eps = fabric.endpoints;
  const [knob, setKnob] = useState<TuneKnob>("qp");
  const [server, setServer] = useState("");
  const [client, setClient] = useState("");
  const [running, setRunning] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, SweepResult>>({});
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);

  const srv = server || eps[0]?.name || "";
  const cli = client || eps[1]?.name || "";
  const spec = TUNE_KNOBS.find((k) => k.knob === knob)!;

  const start = useCallback(async () => {
    if (running) return;
    setRunning(true);
    onRunStateChange?.({ running: true, senders: [cli], receiver: srv });
    setLines([]);
    setResults((prev) => {
      const next = { ...prev };
      delete next[knob];
      return next;
    });
    setError(null);

    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await runSweep(
        { knob, server: srv, client: cli },
        {
          onLine: (l) => setLines((prev) => [...prev, l]),
          onPoint: (point) => {
            setLines((prev) => [...prev, `${point.value}: ${point.err ?? `${point.gbPerSec.toFixed(2)} Gb/s`}`]);
            setResults((prev) => ({
              ...prev,
              [knob]: {
                knob,
                flag: spec.flag,
                mode: "send",
                server: srv,
                client: cli,
                collectedAt: new Date().toISOString(),
                points: [...(prev[knob]?.points ?? []).filter((p) => p.value !== point.value), point],
              },
            }));
          },
          onResult: (res) => setResults((prev) => ({ ...prev, [res.knob]: res })),
          onError: setError,
        },
        ac.signal,
      );
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setRunning(false);
      onRunStateChange?.({ running: false, senders: [], receiver: null });
    }
  }, [running, knob, srv, cli, spec.flag, onRunStateChange]);

  const current = results[knob];

  return (
    <>
      <Panel
        title="Tuning sweep"
        note={spec.lesson}
        actions={
          running ? (
            <div className="row">
              <Spinner />
              <button className="btn btn-danger" onClick={() => abortRef.current?.abort()}>
                Cancel
              </button>
            </div>
          ) : (
            <button className="btn btn-primary" onClick={() => void start()} disabled={eps.length < 2}>
              Run sweep
            </button>
          )
        }
      >
        <div className="toolbar">
          <Field label="Knob">
            <select
              className="select"
              value={knob}
              disabled={running}
              onChange={(e) => setKnob(e.target.value as TuneKnob)}
            >
              {TUNE_KNOBS.map((k) => (
                <option key={k.knob} value={k.knob}>
                  {k.label} ({k.flag})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Server">
            <select className="select" value={srv} disabled={running} onChange={(e) => setServer(e.target.value)}>
              {eps.map((e) => (
                <option key={e.name} value={e.name}>
                  {e.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Client">
            <select className="select" value={cli} disabled={running} onChange={(e) => setClient(e.target.value)}>
              {eps.map((e) => (
                <option key={e.name} value={e.name}>
                  {e.name}
                </option>
              ))}
            </select>
          </Field>
        </div>
        {error && (
          <div style={{ marginTop: 12 }}>
            <Banner kind="error">{error}</Banner>
          </div>
        )}
      </Panel>

      {current && current.points.length > 0 && (
        <Panel title={`${spec.label} · throughput`} note={`${current.client} → ${current.server} · ${current.flag}`}>
          <SweepChart points={current.points} fmtX={spec.fmt} unitX={spec.label} />
          <table className="table" style={{ marginTop: 14 }}>
            <thead>
              <tr>
                <th>{spec.label}</th>
                <th className="num">Throughput</th>
                <th className="num">vs first</th>
              </tr>
            </thead>
            <tbody>
              {current.points.map((p, i) => {
                const baseline = current.points.find((point) => !point.err && point.gbPerSec > 0);
                const ratio = !p.err && baseline ? p.gbPerSec / baseline.gbPerSec : null;
                return (
                  <tr key={p.value}>
                    <td className="mono">{spec.fmt(p.value)}</td>
                    <td className="num tabular">
                      {p.err ? <span className="error">{p.err}</span> : `${p.gbPerSec.toFixed(2)} Gb/s`}
                    </td>
                    <td className="num tabular muted">{i === 0 || ratio === null ? "—" : `${ratio.toFixed(2)}×`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Panel>
      )}

      {(running || lines.length > 0) && (
        <Panel title="Sweep progress">
          <div className="console">{lines.join("\n")}</div>
        </Panel>
      )}
    </>
  );
}
