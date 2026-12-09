import type { ReactNode } from "react";
import { Spinner } from "./ui";
import { isLatencyMode } from "../types";
import type { BenchMode, Endpoint, Fabric } from "../types";
import type { Run } from "../hooks/useLabActions";

interface Props {
  fabric: Fabric;
  selected: string | null;
  paired: string | null;
  busy: boolean;
  step: string;
  latest?: Run;
  onRunPair: (mode: BenchMode) => void;
  onImpair: (kind: "loss" | "delay" | "clear", value?: number) => void;
  onPreset: (kind: "compare" | "verbs", lossPct?: number) => void;
  onIncast: () => void;
  onClearSelection: () => void;
  onCancel: () => void;
}

/**
 * The controls that act on the diagram, beside the diagram.
 *
 * What it offers follows what is selected, because the useful actions are
 * different at each step: nothing selected means whole-fabric experiments,
 * one endpoint means impair or break that endpoint, two means run a verb
 * between them. Showing all of it at once would be a wall of buttons whose
 * relevance you have to work out.
 */
export function ActionsPane(props: Props) {
  const { fabric, selected, paired, busy, step, latest, onCancel } = props;
  const detail = fabric.endpoints.find((e) => e.name === selected) ?? null;

  return (
    <aside className="actions-pane" aria-label="Lab actions">
      {busy && (
        <Section title="Running">
          <div className="pane-step">
            <Spinner />
            <span>{step || "working…"}</span>
          </div>
          <div className="pane-actions" style={{ marginTop: 10 }}>
            <button className="btn btn-danger" onClick={onCancel}>
              Cancel
            </button>
          </div>
        </Section>
      )}

      {paired && selected ? (
        <PairActions {...props} from={selected} to={paired} />
      ) : detail ? (
        <EndpointActions {...props} endpoint={detail} />
      ) : (
        <FabricActions {...props} />
      )}

      {latest && !busy && <LastResult run={latest} />}
    </aside>
  );
}

function Section({ title, children, hint }: { title: string; children: ReactNode; hint?: string }) {
  return (
    <section className="pane-section">
      <header className="pane-head">{title}</header>
      <div className="pane-body">
        {hint && (
          <p className="pane-hint" style={{ marginBottom: 10 }}>
            {hint}
          </p>
        )}
        {children}
      </div>
    </section>
  );
}

/** Nothing selected: whole-fabric experiments. */
function FabricActions({ fabric, busy, onPreset, onIncast }: Props) {
  const ready = fabric.endpoints.length >= 2;
  return (
    <>
      <Section
        title="Experiments"
        hint="Multi-step sequences. The comparisons measure clean first, then impair and re-measure — and leave the impairment in place so you can keep exploring."
      >
        <div className="pane-actions">
          <button className="btn btn-primary" disabled={busy || !ready} onClick={() => onPreset("compare", 1)}>
            Clean vs 1% loss
          </button>
          <button className="btn" disabled={busy || !ready} onClick={() => onPreset("compare", 5)}>
            Clean vs 5% loss
          </button>
          <button className="btn" disabled={busy || !ready} onClick={() => onPreset("verbs")}>
            One-sided vs two-sided
          </button>
          <button className="btn" disabled={busy || fabric.endpoints.length < 3} onClick={onIncast}>
            Incast — all → {fabric.endpoints[0]?.name ?? "first"}
          </button>
        </div>
      </Section>

      <Section title="Select">
        <p className="pane-hint">
          Click an endpoint on the diagram to impair or inspect it. Click a second to run a benchmark between the two.
        </p>
      </Section>
    </>
  );
}

/** One endpoint selected: act on that endpoint. */
function EndpointActions({ endpoint, busy, onImpair, onClearSelection }: Props & { endpoint: Endpoint }) {
  return (
    <>
      <Section title={endpoint.name} hint="Click a second endpoint on the diagram to benchmark between them.">
        <dl style={{ margin: "0 0 12px" }}>
          <KV k="Address" v={endpoint.ip} />
          <KV k="Device" v={endpoint.rxeDev} />
          <KV k="Link" v={endpoint.linkState || "—"} />
          <KV k="Impairment" v={endpoint.impairment ? shortImpair(endpoint.impairment.raw) : "clean"} />
        </dl>
        <div className="pane-actions">
          <button className="btn" disabled={busy} onClick={() => onImpair("loss", 1)}>
            1% packet loss
          </button>
          <button className="btn" disabled={busy} onClick={() => onImpair("loss", 5)}>
            5% packet loss
          </button>
          <button className="btn" disabled={busy} onClick={() => onImpair("delay", 10)}>
            10ms delay
          </button>
          <button className="btn btn-danger" disabled={busy || !endpoint.impairment} onClick={() => onImpair("clear")}>
            Clear impairment
          </button>
        </div>
      </Section>

      <Section title="Selection">
        <div className="pane-actions">
          <button className="btn" onClick={onClearSelection}>
            Deselect
          </button>
        </div>
      </Section>
    </>
  );
}

/** Two endpoints selected: run a verb between them. */
function PairActions({ from, to, busy, onRunPair, onClearSelection }: Props & { from: string; to: string }) {
  return (
    <>
      <Section
        title="Benchmark"
        hint={`${from} sends, ${to} receives. One-sided verbs never involve the receiver’s CPU.`}
      >
        <div className="pane-actions">
          <button className="btn btn-primary" disabled={busy} onClick={() => onRunPair("send")}>
            SEND/RECV
          </button>
          <button className="btn" disabled={busy} onClick={() => onRunPair("write")}>
            RDMA WRITE
          </button>
          <button className="btn" disabled={busy} onClick={() => onRunPair("read")}>
            RDMA READ
          </button>
          <button className="btn" disabled={busy} onClick={() => onRunPair("send-lat")}>
            Latency
          </button>
        </div>
      </Section>

      <Section title="Selection">
        <div className="pane-actions">
          <button className="btn" onClick={onClearSelection}>
            Clear selection
          </button>
        </div>
      </Section>
    </>
  );
}

function LastResult({ run }: { run: Run }) {
  if (run.err) {
    return (
      <Section title="Last run">
        <p className="pane-hint" style={{ color: "var(--down)" }}>
          {run.err}
        </p>
      </Section>
    );
  }
  const lat = isLatencyMode(run.mode);
  return (
    <Section title={`Last run · ${run.mode}`}>
      <dl style={{ margin: 0 }}>
        <KV k="Path" v={`${run.client} → ${run.server}`} />
        {lat ? (
          <>
            <KV k="Typical" v={fmt(run.latTypicalUs, "µs")} />
            <KV k="Min" v={fmt(run.latMinUs, "µs")} />
          </>
        ) : (
          <>
            <KV k="Bandwidth" v={fmt(run.bwAvgGbps, "Gb/s")} strong />
            <KV k="Msg rate" v={fmt(run.msgRateMpps, "Mpps")} />
          </>
        )}
        <KV k="Link" v={run.impaired ? "impaired" : "clean"} />
      </dl>
    </Section>
  );
}

function KV({ k, v, strong }: { k: string; v: string; strong?: boolean }) {
  return (
    <div className="pane-kv">
      <dt>{k}</dt>
      <dd style={strong ? { color: "var(--up)", fontWeight: 650 } : undefined}>{v}</dd>
    </div>
  );
}

function fmt(v: number | undefined, unit: string): string {
  if (!v) return "—";
  return `${v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : v.toFixed(0)} ${unit}`;
}

function shortImpair(raw: string): string {
  return raw.replace(/^qdisc\s+netem\s+\S+\s+root\s+refcnt\s+\d+\s*/, "").trim() || "netem";
}
