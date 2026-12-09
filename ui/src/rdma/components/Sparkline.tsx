/**
 * A 12-point sparkline for a stat tile. Deliberately axis-less and
 * label-less: it carries shape, and the tile's value carries magnitude.
 */
export function Sparkline({
  values,
  tone = "accent",
  width = 108,
  height = 26,
}: {
  values: number[];
  tone?: "accent" | "error";
  width?: number;
  height?: number;
}) {
  if (values.length < 2) {
    return <div style={{ width, height }} aria-hidden />;
  }

  const max = Math.max(...values, 1);
  const stepX = width / (values.length - 1);
  // Leave a pixel of headroom so a peak is not clipped by the viewBox.
  const y = (v: number) => height - 1 - (v / max) * (height - 2);

  const line = values.map((v, i) => `${i === 0 ? "M" : "L"}${(i * stepX).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const area = `${line} L${width},${height} L0,${height} Z`;
  const stroke = tone === "error" ? "var(--chart-impaired)" : "var(--chart-clean)";

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      aria-hidden
      style={{ display: "block", overflow: "visible" }}
    >
      <path d={area} fill={stroke} opacity={0.1} />
      <path d={line} fill="none" stroke={stroke} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
