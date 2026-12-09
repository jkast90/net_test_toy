import type { RouterInterface, RouterState } from "../types";

const BOX_W = 168;
const BOX_H = 74;
const SW_W = 214;
const SW_H = 92;
const GAP = 78;
const PAD = 20;

const W = PAD * 2 + BOX_W * 2 + SW_W + GAP * 2;
const H = PAD * 2 + SW_H + 58;

/**
 * The routed topology: two subnets with a real switch between them.
 *
 * Drawn separately from the flat fabric because it is a different lab, not
 * a view of the same one — two endpoints on their own /24s rather than
 * four on a shared segment. The switch is the subject here, so it gets the
 * middle and the per-port counters hang off its interfaces.
 */
export function RouterDiagram({
  state,
  octets,
}: {
  state: RouterState;
  /** Octets forwarded per interface since the view opened. */
  octets: Record<string, number>;
}) {
  const ifs = state.interfaces ?? [];
  const et1 = ifs.find((i) => i.name === "Ethernet1");
  const et2 = ifs.find((i) => i.name === "Ethernet2");

  const leftX = PAD;
  const swX = PAD + BOX_W + GAP;
  const rightX = swX + SW_W + GAP;
  const midY = PAD + 14;
  const boxY = midY + (SW_H - BOX_H) / 2;

  const running = state.running;
  const swColor = running ? "var(--accent)" : "var(--text-muted)";

  return (
    <div style={{ width: "100%", overflowX: "auto" }}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{ width: "100%", minWidth: 640, height: "auto", display: "block" }}
        role="img"
        aria-label={`Routed topology: two subnets either side of ${state.modelName ?? "a switch"}`}
      >
        <Endpoint
          x={leftX}
          y={boxY}
          name="left"
          ip={ipOf(et1, "10.60.1.1")}
          subnet={netOf(et1)}
          device="rxe_left"
          up={running}
        />

        <Link
          x1={leftX + BOX_W}
          x2={swX}
          y={boxY + BOX_H / 2}
          iface={et1}
          bytes={octets["Ethernet1"] ?? 0}
          running={running}
        />

        {/* The switch */}
        <rect
          x={swX}
          y={midY}
          width={SW_W}
          height={SW_H}
          rx={10}
          fill="var(--bg-raised)"
          stroke={swColor}
          strokeWidth={running ? 2 : 1.5}
          strokeDasharray={running ? undefined : "6 4"}
        />
        <text
          x={swX + SW_W / 2}
          y={midY + 26}
          fontSize={13}
          fontWeight={650}
          textAnchor="middle"
          fill={swColor}
          fontFamily="var(--font-mono)"
        >
          {state.container ?? "cEOS"}
        </text>
        <text x={swX + SW_W / 2} y={midY + 44} fontSize={10.5} textAnchor="middle" fill="var(--text-secondary)">
          {state.modelName ?? "Arista cEOS"}
        </text>
        <text x={swX + SW_W / 2} y={midY + 60} fontSize={10} textAnchor="middle" fill="var(--text-muted)">
          {state.version ? shortVersion(state.version) : "—"}
        </text>
        <text x={swX + SW_W / 2} y={midY + 76} fontSize={10} textAnchor="middle" fill="var(--text-muted)">
          {running ? "forwarding in userspace" : "not running"}
        </text>

        {/* Port labels sit on the switch edges they belong to. */}
        <PortLabel x={swX + 8} y={midY + SW_H + 14} iface={et1} anchor="start" />
        <PortLabel x={swX + SW_W - 8} y={midY + SW_H + 14} iface={et2} anchor="end" />

        <Link
          x1={swX + SW_W}
          x2={rightX}
          y={boxY + BOX_H / 2}
          iface={et2}
          bytes={octets["Ethernet2"] ?? 0}
          running={running}
        />

        <Endpoint
          x={rightX}
          y={boxY}
          name="right"
          ip={ipOf(et2, "10.60.2.1")}
          subnet={netOf(et2)}
          device="rxe_right"
          up={running}
        />
      </svg>
    </div>
  );
}

function Endpoint({
  x,
  y,
  name,
  ip,
  subnet,
  device,
  up,
}: {
  x: number;
  y: number;
  name: string;
  ip: string;
  subnet: string;
  device: string;
  up: boolean;
}) {
  const color = up ? "var(--up)" : "var(--text-muted)";
  return (
    <g>
      <rect
        x={x}
        y={y}
        width={BOX_W}
        height={BOX_H}
        rx={8}
        fill="var(--bg-panel)"
        stroke={color}
        strokeWidth={1.5}
        strokeDasharray={up ? undefined : "5 3"}
      />
      <text
        x={x + 12}
        y={y + 22}
        fontSize={12.5}
        fontWeight={650}
        fill="var(--text-primary)"
        fontFamily="var(--font-mono)"
      >
        {name}
      </text>
      <text x={x + 12} y={y + 40} fontSize={10.5} fill="var(--text-secondary)" fontFamily="var(--font-mono)">
        {ip}
      </text>
      <text x={x + 12} y={y + 56} fontSize={10} fill="var(--text-muted)" fontFamily="var(--font-mono)">
        {device}
      </text>
      <text x={x + BOX_W - 12} y={y + 22} fontSize={9.5} textAnchor="end" fill="var(--text-muted)">
        {subnet}
      </text>
    </g>
  );
}

/** A wire, thickened while it is actually carrying traffic. */
function Link({
  x1,
  x2,
  y,
  iface,
  bytes,
  running,
}: {
  x1: number;
  x2: number;
  y: number;
  iface?: RouterInterface;
  bytes: number;
  running: boolean;
}) {
  const upLink = running && iface?.lineProtocol === "up";
  const busy = bytes > 0;
  return (
    <g>
      <line
        x1={x1}
        y1={y}
        x2={x2}
        y2={y}
        stroke={busy ? "var(--accent)" : upLink ? "var(--border-strong)" : "var(--down)"}
        strokeWidth={busy ? 3 : 1.75}
        strokeDasharray={busy ? "7 5" : upLink ? undefined : "4 3"}
      >
        {busy && <animate attributeName="stroke-dashoffset" from="24" to="0" dur="0.7s" repeatCount="indefinite" />}
      </line>
      {bytes > 0 && (
        <text
          x={(x1 + x2) / 2}
          y={y - 9}
          fontSize={10}
          textAnchor="middle"
          fill="var(--accent)"
          style={{ fontVariantNumeric: "tabular-nums" }}
        >
          {humanBytes(bytes)}
        </text>
      )}
    </g>
  );
}

function PortLabel({
  x,
  y,
  iface,
  anchor,
}: {
  x: number;
  y: number;
  iface?: RouterInterface;
  anchor: "start" | "end";
}) {
  if (!iface) return null;
  return (
    <g>
      <text x={x} y={y} fontSize={10.5} textAnchor={anchor} fill="var(--text-secondary)" fontFamily="var(--font-mono)">
        {iface.name}
      </text>
      <text x={x} y={y + 14} fontSize={10} textAnchor={anchor} fill="var(--text-muted)" fontFamily="var(--font-mono)">
        {iface.ipAddress || "—"}
      </text>
    </g>
  );
}

function ipOf(iface: RouterInterface | undefined, fallback: string): string {
  // The endpoint is .1 on the subnet the switch port serves as .2.
  const addr = iface?.ipAddress?.split("/")[0];
  if (!addr) return fallback;
  const parts = addr.split(".");
  return `${parts.slice(0, 3).join(".")}.1`;
}

function netOf(iface?: RouterInterface): string {
  if (!iface?.ipAddress) return "";
  const [addr, len] = iface.ipAddress.split("/");
  const p = addr.split(".");
  return `${p.slice(0, 3).join(".")}.0/${len ?? "24"}`;
}

/** EOS version strings are long; the release is the part that matters. */
function shortVersion(v: string): string {
  return v.split("-")[0];
}

function humanBytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)} kB`;
  return `${n} B`;
}
