import { useMemo } from "react";
import { useCounters } from "../hooks/useCounters";
import { CounterBars } from "../components/CounterBars";
import { Sparkline } from "../components/Sparkline";
import { Banner, Panel, StatusPill, Tile } from "../components/ui";
import { ERROR_COUNTERS } from "../types";
import type { Fabric } from "../types";

/**
 * Hardware counters, live.
 *
 * These are the numbers real RDMA operators watch, and they turn
 * "throughput dropped" into a mechanism: throughput collapse is the
 * symptom, retransmission and sequence errors are the cause. The view is
 * most useful with traffic running and impairment applied — that is when
 * the deltas move.
 */
export function CountersView({ fabric }: { fabric: Fabric }) {
  const { snapshot, series, error, reset } = useCounters(true);

  const totals = useMemo(() => {
    if (!snapshot) return { errs: 0, cliff: 0, sent: 0, rcvd: 0 };
    let errs = 0,
      cliff = 0,
      sent = 0,
      rcvd = 0;
    for (const d of snapshot.devices) {
      if (!d.present || !d.counters) continue;
      const del = d.deltas ?? {};
      errs += ERROR_COUNTERS.reduce((s, k) => s + (del[k] ?? 0), 0);
      cliff += (d.counters["retry_exceeded_err"] ?? 0) + (d.counters["retry_rnr_exceeded_err"] ?? 0);
      sent += d.counters["sent_pkts"] ?? 0;
      rcvd += d.counters["rcvd_pkts"] ?? 0;
    }
    return { errs, cliff, sent, rcvd };
  }, [snapshot]);

  const unavailable =
    !snapshot || snapshot.devices.length === 0 || snapshot.devices.some((d) => !d.present || !d.counters);
  const errSeries = useMemo(() => series.map((s) => s.totalErrors), [series]);

  if (error && !snapshot) {
    return (
      <Panel title="Counters">
        <Banner kind="error">
          Counters are unavailable: {error}. This view needs the agent’s
          <code> /api/counters</code> endpoint.
        </Banner>
      </Panel>
    );
  }

  return (
    <>
      <Panel
        title="Error counters"
        actions={
          <div className="row">
            <StatusPill
              health={unavailable ? "degraded" : totals.cliff > 0 ? "down" : totals.errs > 0 ? "degraded" : "up"}
              label={
                unavailable
                  ? "counters unavailable"
                  : totals.cliff > 0
                    ? "queue pair died"
                    : totals.errs > 0
                      ? "retransmitting"
                      : "clean"
              }
            />
            <button className="btn" onClick={() => void reset()}>
              Re-baseline
            </button>
          </div>
        }
        note={
          <>
            Deltas per interval, from <code>hw_counters</code>. Throughput collapse is the symptom; these are the cause.
            Apply impairment with traffic running and watch
            <strong> sequence errors</strong> and <strong>duplicate requests</strong> climb.
          </>
        }
      >
        <div className="grid">
          <Tile
            label="Errors this interval"
            value={unavailable ? "—" : totals.errs}
            tone={totals.errs > 0 ? "degraded" : "up"}
            sub={<Sparkline values={errSeries} tone={totals.errs > 0 ? "error" : "accent"} />}
          />
          <Tile
            label="Retry exceeded (total)"
            value={unavailable ? "—" : totals.cliff}
            tone={totals.cliff > 0 ? "down" : "up"}
            sub={
              unavailable
                ? "Waiting for device counters"
                : totals.cliff > 0
                  ? "A queue pair hit the cliff and will not recover"
                  : "No queue pair has given up"
            }
          />
          <Tile label="Packets sent" value={unavailable ? "—" : compact(totals.sent)} />
          <Tile label="Packets received" value={unavailable ? "—" : compact(totals.rcvd)} />
        </div>
      </Panel>

      {(snapshot?.devices ?? []).map((dev) => {
        const ep = fabric.endpoints.find((e) => e.name === dev.endpoint);
        return (
          <Panel
            key={dev.device}
            title={`${dev.endpoint} · ${dev.device}`}
            actions={
              <div className="row">
                {ep?.impairment && <span className="pill pill-degraded">impaired</span>}
                {dev.errorsMoved && <span className="pill pill-degraded">errors moving</span>}
              </div>
            }
          >
            <CounterBars device={dev} />
          </Panel>
        );
      })}

      {snapshot && snapshot.devices.length === 0 && (
        <Panel title="Devices">
          <div className="empty">No devices reporting counters.</div>
        </Panel>
      )}
    </>
  );
}

/** Large raw counts are noise at full precision. */
function compact(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
  return String(n);
}
