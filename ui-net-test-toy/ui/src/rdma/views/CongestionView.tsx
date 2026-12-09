import { useMemo, useState } from "react";
import { useCongestion } from "../hooks/useCongestion";
import { Sparkline } from "../components/Sparkline";
import { Banner, Field, Panel, Spinner, StatusPill, Tile } from "../components/ui";
import type { CongestionInterface } from "../types";

/**
 * ECN signalling, and the half of congestion control this lab cannot have.
 *
 * The point of the view is the gap. ECN marking genuinely works here: RoCE
 * packets are made ECN-capable, a RED qdisc marks CE under queue pressure,
 * and the counter climbs. What does not exist is the response — DCQCN's
 * rate throttling lives in NIC firmware, and rxe emits no Congestion
 * Notification Packets at all. So marks accumulate and nothing acts on
 * them, which is precisely why DCQCN needs hardware.
 *
 * Every place a mark count appears has to say that, or the view implies a
 * feedback loop that is not there.
 */
export function CongestionView() {
  const { state, series, error, busy, enable, disable } = useCongestion(true);
  const [rate, setRate] = useState("200mbit");

  const marks = useMemo(() => series.map((s) => s.delta), [series]);
  // `rate` is omitempty and comes back absent even while enabled, so it
  // cannot be the liveness test. ECT marking plus RED actually installed
  // is what "on" means.
  const active = Boolean(state?.ectEnabled) && (state?.interfaces ?? []).some((i) => i.redInstalled);
  const moving = marks.slice(-5).some((v) => v > 0);

  // "No marks" has two very different meanings, and the counters say which:
  // a queue that never formed, versus drops that were not markable.
  const drops = (state?.interfaces ?? []).reduce((n, i) => n + i.early + i.pdrop, 0);

  return (
    <>
      {error && (
        <div style={{ marginBottom: 16 }}>
          <Banner kind="error">{error}</Banner>
        </div>
      )}

      <Panel
        title="ECN signalling"
        actions={
          <div className="row">
            {busy && <Spinner />}
            <StatusPill
              health={!active ? "down" : moving ? "degraded" : "up"}
              label={!active ? "off" : moving ? "marking" : "armed"}
            />
            {active ? (
              <button className="btn btn-danger" disabled={busy} onClick={() => void disable()}>
                Disable
              </button>
            ) : (
              <button className="btn btn-primary" disabled={busy} onClick={() => void enable(rate)}>
                Enable
              </button>
            )}
          </div>
        }
        note={
          <>
            RoCE packets are marked ECN-capable, and a RED qdisc behind a shaper marks them <strong>CE</strong> under
            queue pressure instead of dropping them. RED only marks when a queue forms, so the shaper is what makes any
            of this observable.
          </>
        }
      >
        <div className="toolbar" style={{ marginBottom: 14 }}>
          <Field label="Shaper rate">
            <input
              className="input"
              type="text"
              value={rate}
              disabled={busy || active}
              onChange={(e) => setRate(e.target.value)}
              placeholder="200mbit"
            />
          </Field>
          {active && state?.rate && (
            <div className="small muted" style={{ alignSelf: "center" }}>
              Shaping at <strong>{state.rate}</strong> — throughput stays pinned here while marks climb.
            </div>
          )}
        </div>

        <div className="grid">
          <Tile
            label="Packets marked (CE)"
            value={state?.markedTotal?.toLocaleString() ?? "—"}
            tone={moving ? "degraded" : undefined}
            sub={<Sparkline values={marks} tone={moving ? "error" : "accent"} />}
          />
          <Tile
            label="ECN-capable marking"
            value={state?.ectEnabled ? "on" : "off"}
            tone={state?.ectEnabled ? "up" : "down"}
            sub={state?.ectEnabled ? "RoCE traffic tagged ECT(0)" : "without this, RED drops instead of marking"}
          />
          <Tile
            label="Dropped anyway"
            value={drops.toLocaleString()}
            tone={drops > 0 ? "degraded" : undefined}
            sub="queue passed max, or packet was not ECN-capable"
          />
        </div>
      </Panel>

      {/*
        The whole reason this view exists. It sits directly under the marks
        so the two are never read apart.
      */}
      <Panel title="Congestion response">
        <div className="row" style={{ alignItems: "flex-start", gap: 12 }}>
          <StatusPill health="down" label="none" />
          <div>
            <p style={{ margin: "0 0 8px", fontSize: 13 }}>
              <strong>Nothing reacts to these marks.</strong> Marking is only half of congestion control: the other half
              is the sender slowing down when it learns the fabric is congested.
            </p>
            <p className="small muted" style={{ margin: 0 }}>
              DCQCN's response lives in NIC firmware — the receiver returns a Congestion Notification Packet and the
              sender's hardware rate limiter backs off. SoftRoCE generates no CNPs and has no rate limiter, so
              throughput here is pinned by the shaper, not by any endpoint deciding to send less. That is the reason
              DCQCN is a hardware feature rather than a driver one.
            </p>
          </div>
        </div>
      </Panel>

      <Panel
        title="Per-link"
        note="RED is installed behind the shaper on each endpoint link. Marks accumulate where the queue actually builds."
      >
        {(state?.interfaces?.length ?? 0) === 0 ? (
          <div className="empty">No links reporting.</div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Link</th>
                <th>RED</th>
                <th className="num">Marked (CE)</th>
                <th className="num">Early drop</th>
                <th className="num">Tail drop</th>
                <th>Reading</th>
              </tr>
            </thead>
            <tbody>
              {(state?.interfaces ?? []).map((i) => (
                <tr key={i.name}>
                  <td className="mono">{i.name}</td>
                  <td>
                    <StatusPill health={i.redInstalled ? "up" : "down"} label={i.redInstalled ? "installed" : "none"} />
                  </td>
                  <td
                    className="num tabular"
                    style={i.marked > 0 ? { color: "var(--degraded)", fontWeight: 650 } : undefined}
                  >
                    {i.marked.toLocaleString()}
                  </td>
                  <td className="num tabular">{i.early.toLocaleString()}</td>
                  <td className="num tabular">{i.pdrop.toLocaleString()}</td>
                  <td className="small muted">{reading(i, state?.ectEnabled ?? false)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <Panel title="Priority Flow Control">
        <div className="row" style={{ alignItems: "flex-start", gap: 12 }}>
          <StatusPill health="down" label="not simulatable" />
          <p className="small muted" style={{ margin: 0 }}>
            802.1Qbb pause frames run between a NIC and a switch. This lab has veth pairs and no switch, and veth has no
            DCB support, so PFC cannot be modelled here even in outline. It is listed rather than omitted because its
            absence is a property of the lab, not an oversight — and because PFC is what real RoCE deployments use to
            make the fabric lossless in the first place.
          </p>
        </div>
      </Panel>
    </>
  );
}

/**
 * Turns a row of counters into the sentence it implies. A bare zero is
 * ambiguous — no queue ever formed, or the queue formed and packets were
 * dropped because they were not markable — and those need different fixes.
 */
function reading(i: CongestionInterface, ect: boolean): string {
  if (!i.redInstalled) return "not shaped — enable ECN to install RED";
  if (i.marked > 0) return "congestion signalled";
  if (i.early > 0 || i.pdrop > 0) {
    return ect ? "queue overflowed past max" : "dropping — traffic is not ECN-capable";
  }
  return "no queue formed — needs sustained load";
}
