import { useCallback, useState } from "react";
import { applyImpairment } from "../api";
import { Banner, Field, Panel, Spinner } from "../components/ui";
import type { Fabric, ImpairRequestInput } from "../types";

type Kind = "loss" | "delay" | "reorder" | "rate";

/**
 * Impairment controls.
 *
 * The reason this view exists: RC queue pairs retransmit, but unlike TCP the
 * retry logic lives in the transport and is bounded. Past a few percent loss
 * you do not get gradual degradation — you get completion status 12 (retry
 * exceeded) and a dead queue pair. That cliff is what real RoCE deployments
 * build lossless fabrics (PFC) to avoid.
 */
export function ImpairView({ fabric, onChanged }: { fabric: Fabric; onChanged: () => void }) {
  const [kind, setKind] = useState<Kind>("loss");
  const [target, setTarget] = useState("");
  const [lossPct, setLossPct] = useState(1);
  const [delayMs, setDelayMs] = useState(10);
  const [jitterMs, setJitterMs] = useState(2);
  const [reorderPct, setReorderPct] = useState(25);
  const [rate, setRate] = useState("100mbit");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const send = useCallback(
    async (req: ImpairRequestInput) => {
      setBusy(true);
      setError(null);
      setNote(null);
      try {
        const res = await applyImpairment(req);
        setNote(
          req.kind === "clear"
            ? `Cleared impairment on ${res.applied.join(", ")}.`
            : `Applied ${req.kind} to ${res.applied.join(", ")}.`,
        );
        onChanged();
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(false);
      }
    },
    [onChanged],
  );

  const apply = useCallback(() => {
    const base: ImpairRequestInput = { kind, endpoint: target || undefined };
    switch (kind) {
      case "loss":
        return send({ ...base, lossPct });
      case "delay":
        return send({ ...base, delayMs, jitterMs });
      case "reorder":
        return send({ ...base, reorderPct });
      case "rate":
        return send({ ...base, rate });
    }
  }, [kind, target, lossPct, delayMs, jitterMs, reorderPct, rate, send]);

  const impaired = fabric.endpoints.filter((e) => e.impairment);

  return (
    <>
      <Panel
        title="Inject impairment"
        note={
          <>
            netem on the endpoint veths. RC queue pairs retransmit, but the retry count is bounded: enough loss and you
            get <strong>status 12 (retry exceeded)</strong> rather than a slowdown. Apply loss, then re-run a benchmark
            to see the cliff.
          </>
        }
        actions={
          <div className="row">
            {busy && <Spinner />}
            <button className="btn btn-danger" disabled={busy} onClick={() => send({ kind: "clear" })}>
              Clear all
            </button>
            <button className="btn btn-primary" disabled={busy} onClick={apply}>
              Apply
            </button>
          </div>
        }
      >
        <div className="toolbar">
          <Field label="Kind">
            <select className="select" value={kind} disabled={busy} onChange={(e) => setKind(e.target.value as Kind)}>
              <option value="loss">Packet loss</option>
              <option value="delay">Delay + jitter</option>
              <option value="reorder">Reordering</option>
              <option value="rate">Rate limit</option>
            </select>
          </Field>
          <Field label="Target">
            <select className="select" value={target} disabled={busy} onChange={(e) => setTarget(e.target.value)}>
              <option value="">All endpoints</option>
              {fabric.endpoints.map((e) => (
                <option key={e.name} value={e.name}>
                  {e.name}
                </option>
              ))}
            </select>
          </Field>

          {kind === "loss" && (
            <Field label="Loss %">
              <input
                className="input"
                type="number"
                min={0}
                max={100}
                step={0.1}
                value={lossPct}
                disabled={busy}
                onChange={(e) => setLossPct(Number(e.target.value))}
              />
            </Field>
          )}
          {kind === "delay" && (
            <>
              <Field label="Delay (ms)">
                <input
                  className="input"
                  type="number"
                  min={0}
                  value={delayMs}
                  disabled={busy}
                  onChange={(e) => setDelayMs(Number(e.target.value))}
                />
              </Field>
              <Field label="Jitter (ms)">
                <input
                  className="input"
                  type="number"
                  min={0}
                  value={jitterMs}
                  disabled={busy}
                  onChange={(e) => setJitterMs(Number(e.target.value))}
                />
              </Field>
            </>
          )}
          {kind === "reorder" && (
            <Field label="Reorder %">
              <input
                className="input"
                type="number"
                min={0}
                max={100}
                value={reorderPct}
                disabled={busy}
                onChange={(e) => setReorderPct(Number(e.target.value))}
              />
            </Field>
          )}
          {kind === "rate" && (
            <Field label="Rate">
              <input
                className="input"
                type="text"
                value={rate}
                disabled={busy}
                onChange={(e) => setRate(e.target.value)}
                placeholder="100mbit"
              />
            </Field>
          )}
        </div>

        <div className="col" style={{ marginTop: 12 }}>
          {error && <Banner kind="error">{error}</Banner>}
          {note && <div className="small muted">{note}</div>}
        </div>
      </Panel>

      <Panel title="Currently applied">
        {impaired.length === 0 ? (
          <div className="empty">No impairment — every link is clean.</div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Endpoint</th>
                <th>Interface</th>
                <th>Impairment</th>
                <th className="num">Loss</th>
                <th className="num">Delay</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {impaired.map((ep) => (
                <tr key={ep.name}>
                  <td className="mono">{ep.name}</td>
                  <td className="mono small">{ep.veth}</td>
                  <td className="mono small" style={{ color: "var(--degraded)" }}>
                    {ep.impairment!.raw}
                  </td>
                  <td className="num">{ep.impairment!.lossPct ? `${ep.impairment!.lossPct}%` : "—"}</td>
                  <td className="num">{ep.impairment!.delayMs ? `${ep.impairment!.delayMs} ms` : "—"}</td>
                  <td className="num">
                    <button className="btn" disabled={busy} onClick={() => send({ kind: "clear", endpoint: ep.name })}>
                      Clear
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}
