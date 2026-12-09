import { useMemo, useState } from "react";
import { isLatencyMode } from "../types";
import type { Run } from "../views/BenchView";

const BAR_H = 20; // ≤24px: the band keeps its leftover as air
const BAND_H = 34;
const LABEL_W = 118;
const VALUE_W = 88;
const PAD_T = 8;

/**
 * Compares runs of one measure. Horizontal bars because the job is
 * "compare magnitude" and the row labels are long.
 *
 * Colour is emphasis + status, not a categorical scale: a run happened on
 * either a clean link or an impaired one, which is a state. The two hues
 * are validated against both panel surfaces — see --chart-* in theme.css.
 */
export function RunChart({ runs }: { runs: Run[] }) {
  const [hover, setHover] = useState<number | null>(null);

  // Latency and bandwidth cannot share an axis, so the chart plots whichever
  // measure the most recent run used and ignores the rest.
  const latency = runs.length > 0 && isLatencyMode(runs[0].mode);

  const rows = useMemo(
    () =>
      runs
        .filter((r) => !r.err && isLatencyMode(r.mode) === latency)
        .map((r) => ({
          run: r,
          value: latency ? (r.latTypicalUs ?? 0) : (r.bwAvgGbps ?? 0),
          impaired: r.impaired,
        }))
        .filter((d) => d.value > 0)
        .slice(0, 8)
        .reverse(),
    [runs, latency],
  );

  if (rows.length < 2) return null;

  const unit = latency ? "µs" : "Gb/s";
  const max = Math.max(...rows.map((d) => d.value));
  const plotW = 340;
  const height = PAD_T + rows.length * BAND_H + 8;
  const totalW = LABEL_W + plotW + VALUE_W;

  return (
    <div>
      <svg
        viewBox={`0 0 ${totalW} ${height}`}
        style={{ width: "100%", maxWidth: totalW, height: "auto", display: "block" }}
        role="img"
        aria-label={`${latency ? "Latency" : "Bandwidth"} across the last ${rows.length} runs, in ${unit}`}
      >
        {/* Baseline. Hairline, solid, recessive — it is not data. */}
        <line x1={LABEL_W} y1={PAD_T} x2={LABEL_W} y2={height - 8} stroke="var(--chart-grid)" strokeWidth={1} />

        {rows.map((d, i) => {
          const y = PAD_T + i * BAND_H;
          const w = Math.max(2, (d.value / max) * plotW);
          const isHover = hover === i;
          const fill = d.impaired ? "var(--chart-impaired)" : "var(--chart-clean)";

          return (
            <g key={`${d.run.startedAt}-${i}`} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              {/* Full-band hit target: bigger than the mark, per interaction spec. */}
              <rect x={0} y={y} width={totalW} height={BAND_H} fill="transparent" />

              <text
                x={LABEL_W - 10}
                y={y + BAR_H / 2 + 4}
                fontSize={11}
                textAnchor="end"
                fill="var(--text-secondary)"
                fontFamily="var(--font-mono)"
              >
                {d.run.mode}
              </text>

              {/* 4px rounded data-end, square at the baseline: draw a rounded
                  rect and square off the baseline side with an overlay. */}
              <g opacity={isHover ? 1 : 0.92}>
                <rect x={LABEL_W} y={y} width={w} height={BAR_H} rx={4} fill={fill} />
                <rect x={LABEL_W} y={y} width={Math.min(4, w)} height={BAR_H} fill={fill} />
              </g>

              {/* Value at the tip — text wears text tokens, never the mark colour. */}
              <text
                x={LABEL_W + w + 8}
                y={y + BAR_H / 2 + 4}
                fontSize={11.5}
                fill="var(--text-primary)"
                style={{ fontVariantNumeric: "tabular-nums" }}
              >
                {fmtValue(d.value)} {unit}
              </text>
            </g>
          );
        })}
      </svg>

      <p className="small muted" style={{ marginTop: 6 }}>
        {latency ? "Typical latency" : "Average bandwidth"} · most recent run last
        {rows.some((d) => d.impaired) && " · amber bars ran on an impaired link"}
      </p>
    </div>
  );
}

function fmtValue(v: number): string {
  return v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : v.toFixed(0);
}
