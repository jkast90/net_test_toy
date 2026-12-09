import { useCallback, useEffect, useState } from "react";
import { getQueuePairs, runChaos } from "../api";
import { Banner, Field, Panel, Spinner, StatusPill } from "../components/ui";
import { CHAOS_ACTIONS } from "../types";
import type { Fabric, QueuePair } from "../types";

/**
 * Failure injection and queue-pair state.
 *
 * The lesson is how RDMA connections die, which is unlike TCP: a queue pair
 * that exhausts its retries goes to ERROR and stays there. Every later post
 * fails immediately and the application must rebuild it — there is no
 * retransmit-and-carry-on. Easier to believe once seen.
 */
export function ChaosView({ fabric }: { fabric: Fabric }) {
  const [qps, setQps] = useState<QueuePair[]>([]);
  const [action, setAction] = useState<string>("kill-container");
  const [endpoint, setEndpoint] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [qpError, setQpError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setQps(await getQueuePairs());
      setQpError(null);
    } catch (e) {
      setQpError(e instanceof Error ? e.message : String(e));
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

  const spec = CHAOS_ACTIONS.find((a) => a.action === action)!;
  const target = endpoint || fabric.endpoints[0]?.name || "";

  const fire = useCallback(async () => {
    setBusy(true);
    setError(null);
    setPending(null);
    try {
      await runChaos(action, spec.needsEndpoint ? target : undefined);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [action, spec.needsEndpoint, target, refresh]);

  // Destructive actions confirm first: some need a full rebuild to undo.
  const request = useCallback(() => {
    if (spec.destructive) setPending(action);
    else void fire();
  }, [spec.destructive, action, fire]);

  const errored = qps.filter((q) => q.state === "ERR").length;

  return (
    <>
      <Panel
        title="Failure injection"
        actions={
          <div className="row">
            {busy && <Spinner />}
            <button className={spec.destructive ? "btn btn-danger" : "btn"} disabled={busy} onClick={request}>
              {spec.label}
            </button>
          </div>
        }
        note={spec.models}
      >
        <div className="toolbar">
          <Field label="Action">
            <select
              className="select"
              value={action}
              disabled={busy}
              onChange={(e) => {
                setAction(e.target.value);
                setPending(null);
              }}
            >
              {CHAOS_ACTIONS.map((a) => (
                <option key={a.action} value={a.action}>
                  {a.label}
                </option>
              ))}
            </select>
          </Field>
          {spec.needsEndpoint && (
            <Field label="Endpoint">
              <select className="select" value={target} disabled={busy} onChange={(e) => setEndpoint(e.target.value)}>
                {fabric.endpoints.map((e) => (
                  <option key={e.name} value={e.name}>
                    {e.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
        </div>

        <p className="small" style={{ marginTop: 12, color: "var(--text-secondary)" }}>
          <strong>Expect:</strong> {spec.expect}
        </p>

        {pending && (
          <div style={{ marginTop: 12 }}>
            <Banner kind="warning">
              <div>
                <div>
                  <strong>{spec.label}</strong>
                  {spec.needsEndpoint && (
                    <>
                      {" "}
                      on <span className="mono">{target}</span>
                    </>
                  )}{" "}
                  — this is destructive and may need a lab restore to undo.
                </div>
                <div className="row" style={{ marginTop: 10 }}>
                  <button className="btn btn-danger" onClick={() => void fire()}>
                    Confirm
                  </button>
                  <button className="btn" onClick={() => setPending(null)}>
                    Cancel
                  </button>
                </div>
              </div>
            </Banner>
          </div>
        )}

        {error && (
          <div style={{ marginTop: 12 }}>
            <Banner kind="error">{error}</Banner>
          </div>
        )}
      </Panel>

      <Panel
        title="Queue pairs"
        actions={
          <StatusPill
            health={errored > 0 ? "down" : "up"}
            label={errored > 0 ? `${errored} in ERROR` : `${qps.length} healthy`}
          />
        }
        note="A queue pair in ERROR does not recover. The application must destroy and rebuild it."
      >
        {qpError ? (
          <Banner kind="error">Queue-pair state unavailable: {qpError}</Banner>
        ) : qps.length === 0 ? (
          <div className="empty">No queue pairs — nothing is connected right now.</div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Device</th>
                <th className="num">QPN</th>
                <th>Type</th>
                <th>State</th>
                <th>Process</th>
              </tr>
            </thead>
            <tbody>
              {qps.map((q) => (
                <tr key={`${q.device}-${q.qpn}`}>
                  <td className="mono">{q.device}</td>
                  <td className="num mono">{q.qpn}</td>
                  <td className="small">{q.type}</td>
                  <td>
                    <StatusPill
                      health={q.state === "ERR" ? "down" : q.state === "RTS" ? "up" : "degraded"}
                      label={q.state}
                    />
                  </td>
                  <td className="small muted mono">{q.process ? `${q.process}${q.pid ? ` (${q.pid})` : ""}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}
