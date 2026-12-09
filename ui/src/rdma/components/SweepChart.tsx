import { useState } from "react";
import type { SweepPoint } from "../types";

const W = 720,
  H = 240;
const M = { top: 18, right: 62, bottom: 38, left: 52 };

/**
 * One tuning curve. A line, because the reader's job is to find the knee —
 * the point past which more of the knob buys nothing.
 *
 * Single series, so there is no legend: the panel title names what is
 * plotted. The value rides the last point as a direct label.
 */
export function SweepChart({
  points,
  fmtX,
  unitX,
}: {
  points: SweepPoint[];
  fmtX: (v: number) => string;
  unitX: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  if (points.length < 2) return null;

  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const maxY = Math.max(1, ...points.filter((p) => !p.err).map((p) => p.gbPerSec)) * 1.1;

  // Knob values are usually powers of two, so the x-axis is by index:
  // even spacing keeps the knee readable instead of crushing it left.
  const x = (i: number) => M.left + (i / (points.length - 1)) * plotW;
  const y = (v: number) => M.top + plotH - (v / maxY) * plotH;

  const line = points
    .map((p, i) =>
      p.err ? "" : `${i === 0 || points[i - 1].err ? "M" : "L"}${x(i).toFixed(1)},${y(p.gbPerSec).toFixed(1)}`,
    )
    .join(" ");
  // Close along the baseline so the fill reads as a wash under the line
  // rather than a block with a hard right edge.
  const area =
    `${line} L${x(points.length - 1).toFixed(1)},${(M.top + plotH).toFixed(1)}` +
    ` L${M.left},${(M.top + plotH).toFixed(1)} Z`;
  const last = points[points.length - 1];

  // Three ticks is enough context without turning the axis into data.
  const ticks = [0, maxY / 2, maxY];

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      style={{ width: "100%", maxWidth: W, height: "auto", display: "block" }}
      role="img"
      aria-label={`Throughput against ${unitX}, ${points.length} points`}
    >
      {ticks.map((t) => (
        <g key={t}>
          <line x1={M.left} y1={y(t)} x2={W - M.right} y2={y(t)} stroke="var(--chart-grid)" strokeWidth={1} />
          <text
            x={M.left - 8}
            y={y(t) + 4}
            fontSize={10}
            textAnchor="end"
            fill="var(--text-muted)"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            {t.toFixed(t >= 10 ? 0 : 1)}
          </text>
        </g>
      ))}

      {!points.some((p) => p.err) && <path d={area} fill="var(--chart-clean)" opacity={0.1} />}
      <path
        d={line}
        fill="none"
        stroke="var(--chart-clean)"
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />

      {points.map((p, i) =>
        p.err ? null : (
          <g key={p.value} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            {/* Hit target larger than the dot, per the interaction spec. */}
            <rect x={x(i) - 14} y={M.top} width={28} height={plotH} fill="transparent" />
            <circle
              cx={x(i)}
              cy={y(p.gbPerSec)}
              r={hover === i ? 5.5 : 4}
              fill="var(--chart-clean)"
              stroke="var(--bg-panel)"
              strokeWidth={2}
            />
            <text
              x={x(i)}
              y={H - 12}
              fontSize={10}
              textAnchor="middle"
              fill={hover === i ? "var(--text-primary)" : "var(--text-muted)"}
            >
              {fmtX(p.value)}
            </text>
            {hover === i && (
              <text
                x={x(i)}
                y={y(p.gbPerSec) - 12}
                fontSize={11}
                textAnchor="middle"
                fill="var(--text-primary)"
                style={{ fontVariantNumeric: "tabular-nums" }}
              >
                {p.gbPerSec.toFixed(2)}
              </text>
            )}
          </g>
        ),
      )}

      {/* Direct end-label instead of a legend. */}
      {hover === null && !last.err && (
        <text
          x={x(points.length - 1) + 10}
          y={y(last.gbPerSec) + 4}
          fontSize={11}
          fill="var(--text-primary)"
          style={{ fontVariantNumeric: "tabular-nums" }}
        >
          {last.gbPerSec.toFixed(2)}
        </text>
      )}

      <text x={M.left + plotW / 2} y={H - 1} fontSize={10} textAnchor="middle" fill="var(--text-muted)">
        {unitX}
      </text>
    </svg>
  );
}
