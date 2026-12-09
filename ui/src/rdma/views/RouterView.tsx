import { useRouter } from "../hooks/useRouter";
import { RouterDiagram } from "../components/RouterDiagram";
import { Banner, Panel, StatusPill, Tile } from "../components/ui";
import type { RouterInterface } from "../types";

/**
 * The routed lab: RoCE across a real Arista switch.
 *
 * This is an alternative topology, not a layer on the flat fabric. The
 * flat lab puts every endpoint on one L2 segment, so nothing is ever
 * routed — which hides the half of RoCEv2 that only matters between
 * subnets. RoCEv2 is UDP/IP precisely so it can be routed, and that is the
 * whole reason it replaced RoCEv1's raw-Ethernet framing.
 */
export function RouterView() {
  const { state, delta, error, loading, refresh, resetBaseline } = useRouter(true);

  if (loading && !state) return <div className="empty">Loading router state…</div>;

  if (error && !state) {
    return (
      <Panel title="Routed topology">
        <Banner kind="error">
          Router state is unavailable: {error}. This view needs the API’s
          <code> /api/router</code> endpoint.
        </Banner>
      </Panel>
    );
  }
  if (!state) return <div className="empty">No router state available.</div>;

  // Three states, and the fix differs for each — so they are never
  // collapsed into one "unavailable".
  if (!state.present) {
    return (
      <Setup
        title="cEOS image not imported"
        body="The Arista cEOS image is not in the VM. It is not redistributable, so it has to be imported from a local copy."
        cmd="sudo docker import /path/to/ceos.tar ceosimage:4.35.1F"
        note={state.message}
        onRetry={refresh}
      />
    );
  }
  if (!state.running) {
    return (
      <Setup
        title="Routed topology is down"
        body="The image is imported but the topology is not built. Bringing it up creates the two subnets and boots the switch between them."
        cmd="sudo rdma-lab-routed up"
        note={state.message}
        onRetry={refresh}
      />
    );
  }

  const ifs = state.interfaces ?? [];
  const neighbors = state.neighbors ?? [];
  const routes = state.routes ?? [];
  const forwarded = Object.values(delta.octets).reduce((a, b) => a + b, 0);
  const errors = ifs.reduce((n, i) => n + i.inErrors + i.outErrors + i.inDiscards + i.outDiscards, 0);

  return (
    <>
      <Panel
        title="Routed topology"
        actions={
          <div className="row">
            <StatusPill health="up" label="forwarding" />
            <button className="btn" onClick={resetBaseline}>
              Reset counters
            </button>
          </div>
        }
        note={
          <>
            RoCEv2 is UDP/IP so that it can be routed — this is the half the flat bridge cannot show. Traffic between
            the two subnets is forwarded by a real <strong>{state.modelName ?? "cEOS"}</strong> switch, and the per-port
            counters below are EOS’s own.
          </>
        }
      >
        <RouterDiagram state={state} octets={delta.octets} />
      </Panel>

      {/*
        Stated up front rather than left to be discovered: cEOS forwards in
        userspace, so this path is ~20x slower than the flat bridge. Without
        saying so, a benchmark here reads as a broken lab.
      */}
      <Panel title="Expect this to be slow">
        <div className="grid" style={{ marginBottom: 12 }}>
          <Tile label="Flat bridge (L2)" value="~4.3 Gb/s" sub="no routing at all" />
          <Tile label="Kernel router namespace" value="~3.9 Gb/s" sub="in-kernel forwarding" />
          <Tile label="Through cEOS" value="~0.18 Gb/s" tone="degraded" sub="userspace dataplane" />
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          That gap is the cost of a software dataplane, not a fault in the setup. The point of this topology is real EOS
          routing, ARP and counters — not throughput.
        </p>
      </Panel>

      <Panel title="Switch">
        <div className="grid">
          <Tile
            label="Forwarded (this session)"
            value={humanBytes(forwarded)}
            sub="since the view opened, or the last reset"
          />
          <Tile
            label="Interface errors"
            value={errors}
            tone={errors > 0 ? "degraded" : "up"}
            sub={errors > 0 ? "discards or errors seen" : "no discards or errors"}
          />
          <Tile label="EOS version" value={state.version?.split("-")[0] ?? "—"} sub={state.arch ?? ""} />
        </div>
      </Panel>

      <Panel
        title="Interfaces"
        note="EOS's own per-port counters. In and out both matter — forwarding is bidirectional."
      >
        <table className="table">
          <thead>
            <tr>
              <th>Port</th>
              <th>Address</th>
              <th>State</th>
              <th className="num">MTU</th>
              <th className="num">In</th>
              <th className="num">Out</th>
              <th className="num">Session</th>
              <th className="num">Errors</th>
            </tr>
          </thead>
          <tbody>
            {ifs.map((i) => (
              <tr key={i.name}>
                <td className="mono">{i.name}</td>
                <td className="mono small">{i.ipAddress || <span className="muted">—</span>}</td>
                <td>
                  <StatusPill health={ifUp(i) ? "up" : "down"} label={i.status || i.lineProtocol} />
                </td>
                <td className="num">{i.mtu || "—"}</td>
                <td className="num tabular">{humanBytes(i.inOctets)}</td>
                <td className="num tabular">{humanBytes(i.outOctets)}</td>
                <td
                  className="num tabular"
                  style={(delta.octets[i.name] ?? 0) > 0 ? { color: "var(--accent)" } : undefined}
                >
                  {humanBytes(delta.octets[i.name] ?? 0)}
                </td>
                <td
                  className="num tabular"
                  style={
                    i.inErrors + i.outErrors + i.inDiscards + i.outDiscards > 0
                      ? { color: "var(--degraded)" }
                      : undefined
                  }
                >
                  {i.inErrors + i.outErrors + i.inDiscards + i.outDiscards}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>

      <Panel
        title="ARP"
        note="An ARP entry for each endpoint is how you tell the switch has actually seen them, rather than merely being configured for them."
      >
        {neighbors.length === 0 ? (
          <div className="empty">No ARP entries yet — nothing has sent through the switch since it booted.</div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Address</th>
                <th>MAC</th>
                <th>Interface</th>
                <th className="num">Age</th>
              </tr>
            </thead>
            <tbody>
              {neighbors.map((n) => (
                <tr key={`${n.address}-${n.interface}`}>
                  <td className="mono">{n.address}</td>
                  <td className="mono small">{n.hwAddress}</td>
                  <td className="mono small">{n.interface}</td>
                  <td className="num small muted">{n.ageSec}s</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <Panel title="Routes">
        {routes.length === 0 ? (
          <div className="empty">No routes reported.</div>
        ) : (
          <table className="table">
            <tbody>
              {routes.map((r) => (
                <tr key={r}>
                  <td className="mono small">{r}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}

/** The two setup states, which differ only in which command fixes them. */
function Setup({
  title,
  body,
  cmd,
  note,
  onRetry,
}: {
  title: string;
  body: string;
  cmd: string;
  note?: string;
  onRetry: () => void;
}) {
  return (
    <Panel
      title="Routed topology"
      actions={
        <button className="btn" onClick={onRetry}>
          Check again
        </button>
      }
    >
      <div style={{ maxWidth: 640 }}>
        <div className="row" style={{ marginBottom: 10 }}>
          <StatusPill health="down" label="not available" />
          <strong style={{ fontSize: 14 }}>{title}</strong>
        </div>
        <p className="small" style={{ color: "var(--text-secondary)" }}>
          {body}
        </p>
        <div className="console" style={{ maxHeight: "none" }}>
          {cmd}
        </div>
        {note && (
          <p className="small muted" style={{ marginTop: 10 }}>
            {note}
          </p>
        )}
        <p className="small muted" style={{ marginTop: 10 }}>
          The flat fabric is unaffected — this is an alternative topology, not a prerequisite for the rest of the lab.
        </p>
      </div>
    </Panel>
  );
}

function ifUp(i: RouterInterface): boolean {
  return i.lineProtocol === "up" || i.status === "connected";
}

function humanBytes(n: number): string {
  if (!n) return "—";
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)} kB`;
  return `${n} B`;
}
