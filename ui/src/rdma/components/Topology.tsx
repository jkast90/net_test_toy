import { useMemo, useState } from "react";
import type { Endpoint, Fabric, Health } from "../types";

/* Layout constants. The diagram is drawn at a fixed logical size and scaled
   by the SVG viewBox, so it stays sharp at any width without measuring. */
const NODE_W = 132;
const NODE_H = 62;
const GAP_X = 34;
const PAD = 28;
const BRIDGE_H = 40;
const TIER_GAP = 58; // bridge -> rxe device
const STACK_GAP = 26; // rxe device -> container

const HEALTH_VAR: Record<Health, string> = {
  up: "var(--up)",
  degraded: "var(--degraded)",
  down: "var(--down)",
};

interface Props {
  fabric: Fabric;
  selected: string | null;
  onSelect: (name: string | null) => void;
  /** Endpoints currently sending, drawn as animated flow along their link. */
  activeSenders?: Set<string>;
  /** Endpoint currently receiving, highlighted as the traffic sink. */
  activeReceiver?: string | null;
  /**
   * Second half of a benchmark pair. When set, the diagram shows the two
   * picked endpoints as sender and receiver so the direction of the run
   * about to happen is visible before it starts.
   */
  paired?: string | null;
  /** Dims nodes and blocks clicks while an action is in flight. */
  disabled?: boolean;
  /**
   * Right-click on an endpoint. `on` distinguishes the veth from the
   * device boxes, so the menu can name what was actually pointed at —
   * netem attaches to the link, which is the thing being impaired.
   */
  onContext?: (ep: Endpoint, on: "link" | "device", x: number, y: number) => void;
}

/**
 * The fabric as a picture: one L2 bridge, and under it a column per endpoint
 * — veth, SoftRoCE device, container.
 *
 * The stacked layout is the point. Each endpoint is three distinct kernel
 * objects that must all be healthy for RDMA to work, and when one is broken
 * the diagram shows which layer failed rather than just "endpoint down".
 */
export function Topology({
  fabric,
  selected,
  onSelect,
  activeSenders,
  activeReceiver,
  paired,
  disabled,
  onContext,
}: Props) {
  const [hover, setHover] = useState<string | null>(null);
  const eps = fabric.endpoints;

  const { width, height, cols, bridgeY, devY, ctrY } = useMemo(() => {
    const n = Math.max(eps.length, 1);
    const w = PAD * 2 + n * NODE_W + (n - 1) * GAP_X;
    const by = PAD;
    const dy = by + BRIDGE_H + TIER_GAP;
    const cy = dy + NODE_H + STACK_GAP;
    return {
      width: w,
      height: cy + NODE_H + PAD,
      bridgeY: by,
      devY: dy,
      ctrY: cy,
      cols: eps.map((_, i) => PAD + i * (NODE_W + GAP_X)),
    };
  }, [eps]);

  const bridgeColor = fabric.bridgeUp ? "var(--accent)" : "var(--down)";

  return (
    <div style={{ width: "100%", overflowX: "auto" }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        style={{ width: "100%", minWidth: Math.min(width, 760), height: "auto", display: "block" }}
        role="img"
        aria-label={`RDMA fabric: ${eps.length} endpoints on bridge ${fabric.bridge}`}
      >
        <defs>
          <filter id="glow" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="3.2" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* ── Bridge: the shared L2 segment ───────────────────────────── */}
        <g>
          <rect
            x={PAD}
            y={bridgeY}
            width={width - PAD * 2}
            height={BRIDGE_H}
            rx={8}
            fill="var(--bg-raised)"
            stroke={bridgeColor}
            strokeWidth={1.5}
            strokeDasharray={fabric.bridgeUp ? undefined : "6 4"}
          />
          <text
            x={PAD + 14}
            y={bridgeY + BRIDGE_H / 2 + 4}
            fontSize={13}
            fontWeight={650}
            fill={bridgeColor}
            fontFamily="var(--font-mono)"
          >
            {fabric.bridge}
          </text>
          <text
            x={width - PAD - 14}
            y={bridgeY + BRIDGE_H / 2 + 4}
            fontSize={11.5}
            fill="var(--text-secondary)"
            textAnchor="end"
          >
            {fabric.subnet} · {fabric.bridgeUp ? "up" : "DOWN"}
          </text>
        </g>

        {/* ── Per-endpoint columns ───────────────────────────────────── */}
        {eps.map((ep, i) => {
          const x = cols[i];
          const cx = x + NODE_W / 2;
          const isSel = selected === ep.name;
          const isHover = hover === ep.name;
          const color = HEALTH_VAR[ep.health];
          const sending = activeSenders?.has(ep.name) ?? false;
          const receiving = activeReceiver === ep.name;
          const active = sending || receiving;
          // A picked pair reads as client -> server: the first click is the
          // sender, the second the receiver.
          const isPairSrc = paired != null && selected === ep.name;
          const isPairDst = paired === ep.name;

          return (
            <g
              key={ep.name}
              onMouseEnter={() => setHover(ep.name)}
              onMouseLeave={() => setHover(null)}
              onClick={() => {
                if (!disabled) onSelect(isSel ? null : ep.name);
              }}
              onContextMenu={(e) => {
                if (!onContext) return;
                e.preventDefault();
                onContext(ep, "device", e.clientX, e.clientY);
              }}
              style={{ cursor: disabled ? "default" : "pointer", opacity: disabled ? 0.6 : 1 }}
            >
              {/* veth: bridge down to the rxe device */}
              <line
                x1={cx}
                y1={bridgeY + BRIDGE_H}
                x2={cx}
                y2={devY}
                // A solid stroke, not the gradient: these lines are exactly
                // vertical, so their bounding box has zero width and a
                // gradient in objectBoundingBox units resolves to nothing —
                // the link vanished precisely while traffic was flowing.
                // The moving dashes already carry flow and direction.
                stroke={active ? "var(--accent)" : ep.netdevUp ? "var(--border-strong)" : "var(--down)"}
                strokeWidth={active ? 3 : 1.75}
                strokeDasharray={active ? "7 5" : ep.netdevUp ? undefined : "4 3"}
                filter={active ? "url(#glow)" : undefined}
              >
                {active && (
                  <animate
                    attributeName="stroke-dashoffset"
                    from={receiving ? "-24" : "24"}
                    to="0"
                    dur="0.7s"
                    repeatCount="indefinite"
                  />
                )}
              </line>

              {/* veth label, offset so it does not sit on the line */}
              <text
                x={cx + 7}
                y={bridgeY + BRIDGE_H + (devY - bridgeY - BRIDGE_H) / 2 + 4}
                fontSize={10.5}
                fill="var(--text-muted)"
                fontFamily="var(--font-mono)"
              >
                {ep.veth}
              </text>

              {/* Invisible hit area over the veth: a 2px line is far too
                  thin to right-click reliably. */}
              <rect
                x={cx - 16}
                y={bridgeY + BRIDGE_H}
                width={32}
                height={devY - bridgeY - BRIDGE_H}
                fill="none"
                pointerEvents="all"
                style={{ cursor: onContext ? "context-menu" : undefined }}
                onContextMenu={(e) => {
                  if (!onContext) return;
                  e.preventDefault();
                  e.stopPropagation();
                  onContext(ep, "link", e.clientX, e.clientY);
                }}
              />

              {/* rxe device */}
              <rect
                x={x}
                y={devY}
                width={NODE_W}
                height={NODE_H}
                rx={8}
                fill={isHover || isSel ? "var(--bg-hover)" : "var(--bg-raised)"}
                stroke={color}
                strokeWidth={isSel ? 2.5 : 1.5}
              />
              {isSel && (
                <rect
                  x={x - 4}
                  y={devY - 4}
                  width={NODE_W + 8}
                  height={NODE_H + 8}
                  rx={11}
                  fill="none"
                  stroke="var(--accent)"
                  strokeWidth={1.5}
                  strokeDasharray="5 3"
                />
              )}
              <text
                x={x + 11}
                y={devY + 21}
                fontSize={12.5}
                fontWeight={650}
                fill="var(--text-primary)"
                fontFamily="var(--font-mono)"
              >
                {ep.rxeDev}
              </text>
              <text x={x + 11} y={devY + 38} fontSize={10.5} fill="var(--text-secondary)">
                {ep.linkState || "no link"}
              </text>
              <text x={x + 11} y={devY + 53} fontSize={10.5} fill="var(--text-muted)">
                MTU {ep.activeMtu || "—"}
              </text>
              <circle cx={x + NODE_W - 13} cy={devY + 15} r={4.5} fill={color} />

              {/* device -> container */}
              <line
                x1={cx}
                y1={devY + NODE_H}
                x2={cx}
                y2={ctrY}
                stroke={ep.containerRunning ? "var(--border-strong)" : "var(--down)"}
                strokeWidth={1.75}
                strokeDasharray={ep.containerRunning ? undefined : "4 3"}
              />

              {/* container */}
              <rect
                x={x}
                y={ctrY}
                width={NODE_W}
                height={NODE_H}
                rx={8}
                fill={isHover || isSel ? "var(--bg-hover)" : "var(--bg-panel)"}
                stroke={ep.containerRunning ? "var(--border-strong)" : "var(--down)"}
                strokeWidth={1.5}
              />
              <text
                x={x + 11}
                y={ctrY + 21}
                fontSize={12.5}
                fontWeight={650}
                fill="var(--text-primary)"
                fontFamily="var(--font-mono)"
              >
                {ep.name}
              </text>
              <text x={x + 11} y={ctrY + 38} fontSize={10.5} fill="var(--text-secondary)" fontFamily="var(--font-mono)">
                {ep.ip}
              </text>
              <text x={x + 11} y={ctrY + 53} fontSize={10.5} fill="var(--text-muted)">
                {ep.containerRunning ? "running" : "stopped"}
              </text>

              {/* Impairment is the single most important thing to notice on
                  this diagram, so it gets its own badge on the column. */}
              {ep.impairment && (
                <g>
                  <rect
                    x={x + NODE_W - 46}
                    y={ctrY + NODE_H - 22}
                    width={38}
                    height={16}
                    rx={8}
                    fill="var(--degraded-bg)"
                    stroke="var(--degraded)"
                    strokeWidth={1}
                  />
                  <text
                    x={x + NODE_W - 27}
                    y={ctrY + NODE_H - 10.5}
                    fontSize={9.5}
                    fontWeight={700}
                    fill="var(--degraded)"
                    textAnchor="middle"
                  >
                    {impairBadge(ep.impairment)}
                  </text>
                </g>
              )}

              {sending && <FlowTag x={cx} y={ctrY - 8} label="TX" />}
              {receiving && <FlowTag x={cx} y={ctrY - 8} label="RX" />}
              {!active && isPairSrc && <FlowTag x={cx} y={ctrY - 8} label="FROM" muted />}
              {!active && isPairDst && <FlowTag x={cx} y={ctrY - 8} label="TO" muted />}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function FlowTag({ x, y, label, muted }: { x: number; y: number; label: string; muted?: boolean }) {
  const w = label.length > 2 ? 40 : 30;
  return (
    <g>
      <rect
        x={x - w / 2}
        y={y - 13}
        width={w}
        height={16}
        rx={8}
        fill={muted ? "var(--bg-raised)" : "var(--accent)"}
        stroke={muted ? "var(--accent)" : "none"}
        strokeWidth={muted ? 1 : 0}
      />
      <text
        x={x}
        y={y - 1.5}
        fontSize={10}
        fontWeight={700}
        fill={muted ? "var(--accent)" : "var(--on-accent)"}
        textAnchor="middle"
      >
        {label}
      </text>
    </g>
  );
}

/** Shortest honest label for an impairment badge. */
function impairBadge(imp: NonNullable<Endpoint["impairment"]>): string {
  if (imp.lossPct) return `${imp.lossPct}%`;
  if (imp.delayMs) return `${imp.delayMs}ms`;
  if (imp.reorderPct) return `ro ${imp.reorderPct}%`;
  if (imp.rate) return imp.rate;
  return "netem";
}
