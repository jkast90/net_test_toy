import { useCallback, useEffect, useState } from "react";
import { getLoad, startLoad, stopLoad } from "../api";
import { Banner, Field, Panel, Spinner, StatusPill, Tile } from "../components/ui";
import type { Fabric, LoadState } from "../types";

/**
 * Continuous background load.
 *
 * Benchmarks are one-shot; this keeps traffic in flight so impairment can
 * be applied *while* data is moving. That is the realistic case, and it is
 * what makes the counters view worth watching.
 */
export function LoadView({ fabric }: { fabric: Fabric }) {
  const [state, setState] = useState<LoadState | null>(null);
  const [topology, setTopology] = useState("pairwise");
  const [mode, setMode] = useState("send");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setState(await getLoad());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    const initial = setTimeout(() => void refresh(), 0);
    const id = setInterval(() => void refresh(), 3000);
    return () => {
      clearTimeout(initial);
      clearInterval(id);
    };
  }, [refresh]);

  const act = useCallback(async (fn: () => Promise<LoadState>) => {
    setBusy(true);
    setError(null);
    try {
      setState(await fn());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, []);

  const running = state?.running ?? false;
  const flows = state?.flows ?? [];
  const totalGbps = flows.reduce((s, f) => s + (f.gbPerSec ?? 0), 0);

  if (error && !state) {
    return (
      <Panel title="Continuous load">
        <Banner kind="error">
          Load control is unavailable: {error}. This view needs the agent’s
          <code> /api/load</code> endpoints.
        </Banner>
      </Panel>
    );
  }

  return (
    <>
      <Panel
        title="Continuous load"
        actions={
          <div className="row">
            {busy && <Spinner />}
            <StatusPill
              health={state?.error ? "degraded" : running ? "up" : "down"}
              label={state?.error ? "unverified" : running ? "running" : "stopped"}
            />
            {running ? (
              <button className="btn btn-danger" disabled={busy} onClick={() => void act(stopLoad)}>
                Stop load
              </button>
            ) : (
              <button
                className="btn btn-primary"
                disabled={busy}
                onClick={() => void act(() => startLoad({ topology, mode }))}
              >
                Start load
              </button>
            )}
          </div>
        }
        note={
          <>
            Keeps traffic in flight so impairment can be applied to a live fabric. Start this, then inject loss and
            watch the counters — that is the sequence the lab is built around.
          </>
        }
      >
        <div className="toolbar">
          <Field label="Topology">
            <select
              className="select"
              value={topology}
              disabled={running || busy}
              onChange={(e) => setTopology(e.target.value)}
            >
              <option value="pairwise">Pairwise — a↔b, c↔d</option>
              <option value="incast">Incast — everyone → {fabric.endpoints[0]?.name ?? "first"}</option>
            </select>
          </Field>
          <Field label="Verb">
            <select
              className="select"
              value={mode}
              disabled={running || busy}
              onChange={(e) => setMode(e.target.value)}
            >
              <option value="send">SEND/RECV (two-sided)</option>
              <option value="write">RDMA WRITE (one-sided)</option>
              <option value="read">RDMA READ (one-sided)</option>
            </select>
          </Field>
        </div>

        {(error || state?.error) && (
          <div style={{ marginTop: 12 }}>
            <Banner kind="error">{error || state?.error}</Banner>
          </div>
        )}
      </Panel>

      {running && (
        <Panel title="Flows">
          <div className="grid" style={{ marginBottom: 14 }}>
            <Tile label="Aggregate" value={totalGbps > 0 ? `${totalGbps.toFixed(2)} Gb/s` : "—"} tone="up" />
            <Tile label="Flows" value={flows.length} />
            <Tile label="Topology" value={state?.topology ?? "—"} />
          </div>
          <table className="table">
            <thead>
              <tr>
                <th>Client</th>
                <th>Server</th>
                <th>Tool</th>
                <th className="num">Port</th>
                <th className="num">Throughput</th>
              </tr>
            </thead>
            <tbody>
              {flows.map((f) => (
                <tr key={`${f.client}-${f.server}-${f.port}`}>
                  <td className="mono">{f.client}</td>
                  <td className="mono">{f.server}</td>
                  <td className="mono small">{f.tool}</td>
                  <td className="num mono small">{f.port}</td>
                  <td className="num tabular">
                    {f.gbPerSec ? `${f.gbPerSec.toFixed(2)} Gb/s` : <span className="muted">—</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
    </>
  );
}
