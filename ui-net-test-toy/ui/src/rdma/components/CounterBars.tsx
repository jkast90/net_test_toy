import { COUNTERS } from "../types";
import type { CounterSet } from "../types";

/**
 * Per-counter deltas for one device, as a compact bar list.
 *
 * Deltas rather than absolutes: cumulative counters are large and
 * uninformative, and the question this view answers is "what moved just
 * now". A counter that did not move is dimmed rather than hidden, so the
 * list does not reflow while you are watching it.
 */
export function CounterBars({ device }: { device: CounterSet }) {
  if (!device.present || !device.counters) return <div className="empty">Device counters unavailable.</div>;
  const deltas = device.deltas ?? {};
  const shown = COUNTERS.filter((c) => c.kind !== "volume");
  const max = Math.max(1, ...shown.map((c) => deltas[c.key] ?? 0));

  return (
    <table className="table counter-table">
      <tbody>
        {shown.map((c) => {
          const d = deltas[c.key] ?? 0;
          const total = device.counters[c.key] ?? 0;
          const moved = d > 0;
          // An RNR is an application flow-control problem, not fabric
          // damage, so it never wears the cliff colour.
          const hue =
            c.kind === "rnr" ? "var(--text-secondary)" : c.kind === "cliff" ? "var(--down)" : "var(--chart-impaired)";

          return (
            <tr key={c.key} title={c.hint} style={{ opacity: moved ? 1 : 0.45 }}>
              <td style={{ width: 150 }}>
                <span className="small">{c.label}</span>
                {c.kind === "cliff" && moved && (
                  <span className="pill pill-down" style={{ marginLeft: 6 }}>
                    cliff
                  </span>
                )}
              </td>
              <td style={{ width: 120 }}>
                <div style={{ height: 8, background: "var(--bg-inset)", borderRadius: 4, overflow: "hidden" }}>
                  <div
                    style={{
                      width: `${(d / max) * 100}%`,
                      height: "100%",
                      background: hue,
                      borderRadius: 4,
                      transition: "width 300ms ease",
                    }}
                  />
                </div>
              </td>
              <td className="num mono small" style={{ width: 64, color: moved ? hue : undefined }}>
                {moved ? `+${d}` : "0"}
              </td>
              <td className="num mono small muted" style={{ width: 88 }}>
                {total.toLocaleString()}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
