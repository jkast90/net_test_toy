import { useCallback, useEffect, useRef, useState } from "react";
import { Topology } from "../components/Topology";
import { ActionsPane } from "../components/ActionsPane";
import { ContextMenu, type ContextTarget } from "../components/ContextMenu";
import { Banner, Panel, Spinner, StatusPill } from "../components/ui";
import { useLabActions, type Run } from "../hooks/useLabActions";
import type { BenchMode, Endpoint, Fabric, IncastResult, RunState } from "../types";

/** A finished preset, kept beside the diagram for comparison. */
interface Comparison {
  lossPct: number;
  clean?: Run;
  impaired?: Run;
}

/**
 * The fabric as a picture you can operate, with its controls beside it.
 *
 * The diagram is the control surface rather than an illustration: click an
 * endpoint to impair it, click a second to benchmark between them. Keeping
 * the actions in a pane to the right means the thing you can do with a
 * selection appears without scrolling away from what you selected.
 */
export function FabricView({
  fabric,
  onChanged,
  onRunStateChange,
}: {
  fabric: Fabric;
  onChanged: () => void | Promise<void>;
  onRunStateChange?: (state: RunState) => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const [paired, setPaired] = useState<string | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [incastResult, setIncastResult] = useState<IncastResult | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [menu, setMenu] = useState<ContextTarget | null>(null);
  const consoleRef = useRef<HTMLDivElement>(null);

  const { activity, runs, lines, error, bench, incast, impair, cancel, finish, clearError, reportError } =
    useLabActions(onChanged, onRunStateChange);

  useEffect(() => {
    const el = consoleRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines]);

  const detail = fabric.endpoints.find((e) => e.name === selected) ?? null;
  const busy = activity.busy;

  // First click picks a source, the second a target. A third click starts
  // over rather than swapping the target: once a pair is complete the next
  // click is far more likely to mean "actually, this endpoint".
  const handleSelect = useCallback(
    (name: string | null) => {
      if (name === null) {
        setSelected(null);
        setPaired(null);
        return;
      }
      if (paired) {
        setSelected(name);
        setPaired(null);
        return;
      }
      if (selected === name) {
        setSelected(null);
        setPaired(null);
        return;
      }
      if (selected) {
        setPaired(name);
        return;
      }
      setSelected(name);
    },
    [selected, paired],
  );

  const clearSelection = useCallback(() => {
    setSelected(null);
    setPaired(null);
  }, []);

  const runPair = useCallback(
    async (mode: BenchMode) => {
      if (!selected || !paired) return;
      setComparison(null);
      setIncastResult(null);
      try {
        await bench({
          mode,
          client: selected,
          server: paired,
          duration: 5,
          impaired: fabric.endpoints.some((e) => e.impairment),
        });
      } catch (failure) {
        reportError(failure);
      } finally {
        finish();
      }
    },
    [selected, paired, bench, finish, reportError, fabric.endpoints],
  );

  const impairOne = useCallback(
    async (kind: "loss" | "delay" | "clear", value?: number) => {
      if (!detail) return;
      const req =
        kind === "loss"
          ? { kind, endpoint: detail.name, lossPct: value }
          : kind === "delay"
            ? { kind, endpoint: detail.name, delayMs: value, jitterMs: 0 }
            : { kind: "clear" as const, endpoint: detail.name };
      try {
        await impair(req, `${kind} on ${detail.name}`);
      } catch (failure) {
        reportError(failure);
      } finally {
        finish();
      }
    },
    [detail, impair, finish, reportError],
  );

  /** Impairs an endpoint by name — what the context menu drives. */
  const impairNamed = useCallback(
    async (name: string, kind: "loss" | "delay" | "rate" | "clear", value?: number, jitter?: number) => {
      const req =
        kind === "loss"
          ? { kind, endpoint: name, lossPct: value }
          : kind === "delay"
            ? { kind, endpoint: name, delayMs: value, jitterMs: jitter ?? 0 }
            : kind === "rate"
              ? { kind, endpoint: name, rate: `${value}mbit` }
              : { kind: "clear" as const, endpoint: name };
      try {
        await impair(req, `${kind} on ${name}`);
      } catch (failure) {
        reportError(failure);
      } finally {
        finish();
      }
    },
    [impair, finish, reportError],
  );

  const handleContext = useCallback(
    (ep: Endpoint, on: "link" | "device", x: number, y: number) => {
      if (busy) return;
      setMenu({ endpoint: ep, on, x, y });
    },
    [busy],
  );

  /**
   * The headline experiment: the same benchmark clean and under loss. RC
   * queue pairs retransmit, but the retry count is bounded, so this shows
   * a cliff rather than gentle degradation.
   */
  const runPreset = useCallback(
    async (kind: "compare" | "verbs", lossPct = 1) => {
      setNote(null);
      setIncastResult(null);
      const server = fabric.endpoints[0]?.name ?? "";
      const client = fabric.endpoints[1]?.name ?? "";
      try {
        if (kind === "verbs") {
          setComparison(null);
          await bench({ mode: "send", server, client, duration: 5, impaired: false, label: "two-sided" });
          await bench({ mode: "write", server, client, duration: 5, impaired: false, label: "one-sided" });
          setNote("SEND is two-sided; WRITE is one-sided — the receiver’s CPU never sees it.");
          return;
        }

        setComparison({ lossPct });
        // Clean baseline first, so a failure under loss cannot be blamed on
        // a fabric that was already broken. This discards impairment the
        // operator set by hand, so say so rather than doing it silently.
        const hadImpairment = fabric.endpoints.some((e) => e.impairment);
        if (hadImpairment) {
          setNote("Existing impairment was cleared to take a clean baseline.");
        }
        await impair({ kind: "clear" }, "clearing impairment");
        await bench({
          mode: "send",
          server,
          client,
          duration: 5,
          impaired: false,
          label: "clean",
          onResult: (clean) => setComparison((c) => c && { ...c, clean }),
        });

        await impair({ kind: "loss", lossPct }, `applying ${lossPct}% loss`);
        await bench({
          mode: "send",
          server,
          client,
          duration: 5,
          impaired: true,
          label: "impaired",
          onResult: (impaired) => setComparison((c) => c && { ...c, impaired }),
        });

        // Deliberately end impaired. The interesting state is the broken
        // one: counters are still climbing, queue pairs may be in ERROR, and
        // you will usually want to keep poking at it. Clearing here would
        // repair the fabric at exactly the moment it got interesting.
        setNote(
          `Still running with ${lossPct}% loss — clear it from the pane or the right-click menu when you are done.`,
        );
      } catch (failure) {
        reportError(failure);
      } finally {
        finish();
        // The diagram's badges come from the polled fabric, so pull it once
        // more here rather than leaving the picture up to five seconds
        // behind the state the sequence just left the lab in.
        onChanged();
      }
    },
    [fabric.endpoints, bench, impair, finish, reportError, onChanged],
  );

  const runIncastAll = useCallback(async () => {
    setNote(null);
    setComparison(null);
    const receiver = fabric.endpoints[0]?.name ?? "";
    const senders = fabric.endpoints.filter((e) => e.name !== receiver).map((e) => e.name);
    try {
      const res = await incast(receiver, senders, 8);
      setIncastResult(res);
    } catch (failure) {
      reportError(failure);
    } finally {
      finish();
    }
  }, [fabric.endpoints, incast, finish, reportError]);

  const latest = runs[0];
  const cleanBw = comparison?.clean?.bwAvgGbps;
  const dirtyBw = comparison?.impaired?.bwAvgGbps;
  const ratio = cleanBw && dirtyBw ? dirtyBw / cleanBw : null;

  return (
    <>
      {error && (
        <div style={{ marginBottom: 16 }}>
          <Banner kind="error">
            {error}
            <button className="btn" style={{ marginLeft: 8 }} onClick={clearError}>
              Dismiss
            </button>
          </Banner>
        </div>
      )}

      <div className="workbench">
        <div>
          <Panel
            title="Fabric"
            actions={
              <div className="row">
                {busy && (
                  <>
                    <Spinner />
                    <span className="small muted">{activity.step}</span>
                  </>
                )}
                <StatusPill health={fabric.health} />
              </div>
            }
            note={
              paired ? (
                <>
                  Ready: <strong>{selected}</strong> → <strong>{paired}</strong>. Pick a verb in the pane.
                </>
              ) : selected ? (
                <>
                  Selected <strong>{selected}</strong>. Click a second endpoint to benchmark between them.
                </>
              ) : (
                <>Click an endpoint to act on it, or two to run a benchmark between them.</>
              )
            }
          >
            <Topology
              fabric={fabric}
              selected={selected}
              onSelect={handleSelect}
              paired={paired}
              disabled={busy}
              onContext={handleContext}
              activeSenders={new Set(activity.senders)}
              activeReceiver={activity.receiver}
            />
          </Panel>

          {comparison && (
            <Panel
              title={`Clean vs ${comparison.lossPct}% loss`}
              note={
                <>
                  Same benchmark, same pair, one variable. RC queue pairs retransmit, but the retry count is bounded —
                  so this is a cliff, not a gentle slope.
                </>
              }
            >
              <div className="grid" style={{ marginBottom: 16 }}>
                <Card label="Clean link" run={comparison.clean} pending={busy && !comparison.clean} />
                <Card
                  label={`${comparison.lossPct}% packet loss`}
                  run={comparison.impaired}
                  pending={busy && !!comparison.clean && !comparison.impaired}
                  degraded
                />
                <div className="tile">
                  <div className="tile-label">Effect</div>
                  <div
                    className="tile-value tabular"
                    style={{ color: ratio !== null && ratio < 0.5 ? "var(--down)" : undefined }}
                  >
                    {ratio === null ? "—" : ratio < 0.01 ? "collapsed" : `${(ratio * 100).toFixed(0)}%`}
                  </div>
                  <div className="tile-sub">
                    {ratio !== null && ratio < 0.5
                      ? "of clean throughput — this is the cliff, not a slowdown"
                      : "of clean throughput"}
                  </div>
                </div>
              </div>

              <ComparisonTable lossPct={comparison.lossPct} clean={comparison.clean} impaired={comparison.impaired} />

              {note && (
                <p className="small muted" style={{ marginTop: 12 }}>
                  {note}
                </p>
              )}
            </Panel>
          )}

          {incastResult && (
            <Panel
              title="Incast"
              note={
                <>
                  {incastResult.senders.length} senders → <strong>{incastResult.receiver}</strong>. Compare each sender
                  against a single point-to-point run.
                </>
              }
            >
              <div className="grid" style={{ marginBottom: 12 }}>
                <div className="tile">
                  <div className="tile-label">Aggregate</div>
                  <div className="tile-value tabular" style={{ color: "var(--up)" }}>
                    {incastResult.totalGbps.toFixed(2)} Gb/s
                  </div>
                </div>
              </div>
              <table className="table">
                <thead>
                  <tr>
                    <th>Sender</th>
                    <th className="num">Bandwidth</th>
                    <th className="num">Msg rate</th>
                  </tr>
                </thead>
                <tbody>
                  {incastResult.senders.map((s) => (
                    <tr key={s.name}>
                      <td className="mono">{s.name}</td>
                      <td className="num tabular">{s.bwGbps ? `${s.bwGbps.toFixed(2)} Gb/s` : "—"}</td>
                      <td className="num tabular">{s.msgRateMpps ? s.msgRateMpps.toFixed(3) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )}

          {note && !comparison && (
            <Panel title="Note">
              <p className="small muted" style={{ margin: 0 }}>
                {note}
              </p>
            </Panel>
          )}

          {(busy || lines.length > 0) && (
            <Panel title="Output">
              <div className="console" ref={consoleRef}>
                {lines.join("\n")}
              </div>
            </Panel>
          )}

          {!selected && !paired && (
            <Panel title="Endpoints">
              <table className="table">
                <thead>
                  <tr>
                    <th>Endpoint</th>
                    <th>IP</th>
                    <th>Device</th>
                    <th>Link</th>
                    <th>Port</th>
                    <th className="num">MTU</th>
                    <th>Impairment</th>
                    <th>Health</th>
                  </tr>
                </thead>
                <tbody>
                  {fabric.endpoints.map((ep) => (
                    <tr key={ep.name} onClick={() => handleSelect(ep.name)} style={{ cursor: "pointer" }}>
                      <td className="mono">{ep.name}</td>
                      <td className="mono">{ep.ip}</td>
                      <td className="mono">{ep.rxeDev}</td>
                      <td>{ep.linkState || <span className="muted">—</span>}</td>
                      <td>{ep.portState || <span className="muted">—</span>}</td>
                      <td className="num">{ep.activeMtu || "—"}</td>
                      <td className="mono small">
                        {ep.impairment ? (
                          <span style={{ color: "var(--degraded)" }}>{shortImpair(ep.impairment.raw)}</span>
                        ) : (
                          <span className="muted">clean</span>
                        )}
                      </td>
                      <td>
                        <StatusPill health={ep.health} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )}
        </div>

        <ActionsPane
          fabric={fabric}
          selected={selected}
          paired={paired}
          busy={busy}
          step={activity.step}
          latest={latest}
          onRunPair={(mode) => void runPair(mode)}
          onImpair={(kind, v) => void impairOne(kind, v)}
          onPreset={(kind, loss) => void runPreset(kind, loss)}
          onIncast={() => void runIncastAll()}
          onClearSelection={clearSelection}
          onCancel={cancel}
        />
      </div>

      {menu && (
        <ContextMenu
          target={menu}
          busy={busy}
          onImpair={(name, kind, v, j) => void impairNamed(name, kind, v, j)}
          onBenchFrom={(name) => {
            setSelected(name);
            setPaired(null);
          }}
          onClose={() => setMenu(null)}
        />
      )}
    </>
  );
}

/**
 * The two runs side by side.
 *
 * Tiles carry the headline; this carries the detail — every metric for
 * both runs with the change spelled out, so "iterations fell by 99%" is
 * readable rather than something to work out from two numbers.
 */
function ComparisonTable({ lossPct, clean, impaired }: { lossPct: number; clean?: Run; impaired?: Run }) {
  if (!clean && !impaired) return null;

  const rows: { label: string; get: (r?: Run) => number | undefined; unit: string; better: "high" | "low" }[] = [
    { label: "Average bandwidth", get: (r) => r?.bwAvgGbps, unit: "Gb/s", better: "high" },
    { label: "Message rate", get: (r) => r?.msgRateMpps, unit: "Mpps", better: "high" },
    { label: "Iterations", get: (r) => r?.iterations, unit: "", better: "high" },
    { label: "Message size", get: (r) => r?.msgBytes, unit: "B", better: "high" },
  ];

  return (
    <table className="table">
      <thead>
        <tr>
          <th>Metric</th>
          <th className="num">Clean link</th>
          <th className="num">{lossPct}% loss</th>
          <th className="num">Change</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const a = row.get(clean);
          const b = row.get(impaired);
          // Message size is a setting, not a result: it does not "change".
          const comparable = row.label !== "Message size" && a && b;
          const delta = comparable ? (b! - a!) / a! : null;
          const worse = delta !== null && (row.better === "high" ? delta < -0.05 : delta > 0.05);

          return (
            <tr key={row.label}>
              <td>{row.label}</td>
              <td className="num tabular">{num(a, row.unit)}</td>
              <td className="num tabular" style={worse ? { color: "var(--degraded)" } : undefined}>
                {num(b, row.unit)}
              </td>
              <td
                className="num tabular"
                style={worse ? { color: "var(--down)", fontWeight: 650 } : { color: "var(--text-muted)" }}
              >
                {delta === null
                  ? "—"
                  : Math.abs(delta) < 0.005
                    ? "no change"
                    : `${delta > 0 ? "+" : ""}${(delta * 100).toFixed(delta > -0.995 ? 0 : 1)}%`}
              </td>
            </tr>
          );
        })}
        <tr>
          <td>Result</td>
          <td className="num">{verdict(clean)}</td>
          <td className="num">{verdict(impaired)}</td>
          <td className="num muted">—</td>
        </tr>
      </tbody>
    </table>
  );
}

function num(v: number | undefined, unit: string): string {
  if (v === undefined || v === 0) return "—";
  const s = v >= 10000 ? v.toLocaleString() : v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : v.toFixed(0);
  return unit ? `${s} ${unit}` : s;
}

function verdict(run?: Run) {
  if (!run) return <span className="muted">—</span>;
  if (run.err) return <span style={{ color: "var(--down)" }}>failed</span>;
  return <span style={{ color: "var(--up)" }}>completed</span>;
}

function Card({ label, run, pending, degraded }: { label: string; run?: Run; pending?: boolean; degraded?: boolean }) {
  const bw = run?.bwAvgGbps;
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value tabular" style={degraded && bw ? { color: "var(--degraded)" } : undefined}>
        {pending ? <Spinner /> : run?.err ? "failed" : bw ? `${bw.toFixed(2)} Gb/s` : "—"}
      </div>
      <div className="tile-sub">
        {run?.err ? run.err.slice(0, 60) : run ? `${run.iterations?.toLocaleString() ?? "—"} iterations` : "waiting"}
      </div>
    </div>
  );
}

/** tc's qdisc line minus the boilerplate prefix, identical on every row. */
function shortImpair(raw: string): string {
  return raw.replace(/^qdisc\s+netem\s+\S+\s+root\s+refcnt\s+\d+\s*/, "").trim() || "netem";
}
