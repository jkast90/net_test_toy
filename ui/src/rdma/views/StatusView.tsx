import { Banner, Panel, StatusPill, Tile } from "../components/ui";
import type { Fabric } from "../types";

/**
 * The kernel-level preconditions, as a dashboard.
 *
 * The sysctls are the subtle ones. accept_local=1 and rp_filter=0 are not
 * tuning: without them the kernel drops RoCE packets whose source address is
 * also local — which is every packet in this lab — and nothing reports an
 * error anywhere.
 */
export function StatusView({ fabric }: { fabric: Fabric }) {
  const up = fabric.endpoints.filter((e) => e.health === "up").length;
  const impaired = fabric.endpoints.filter((e) => e.impairment).length;
  const modulesOK = fabric.modules.filter((m) => m.required).every((m) => m.loaded);
  const sysctlsOK = fabric.sysctls.every((s) => s.ok);

  return (
    <>
      {fabric.warnings && fabric.warnings.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          {fabric.warnings.map((w) => (
            <Banner key={w} kind="warning">
              {w}
            </Banner>
          ))}
        </div>
      )}

      <Panel title="Overview" actions={<StatusPill health={fabric.health} />}>
        <div className="grid">
          <Tile
            label="Endpoints up"
            value={`${up} / ${fabric.endpoints.length}`}
            tone={up === fabric.endpoints.length ? "up" : up === 0 ? "down" : "degraded"}
          />
          <Tile
            label="Bridge"
            value={fabric.bridgeUp ? "up" : "down"}
            sub={fabric.bridge}
            tone={fabric.bridgeUp ? "up" : "down"}
          />
          <Tile
            label="Impaired links"
            value={impaired}
            tone={impaired === 0 ? "up" : "degraded"}
            sub={impaired === 0 ? "all clean" : "netem applied"}
          />
          <Tile label="Subnet" value={fabric.subnet} />
        </div>
      </Panel>

      <Panel
        title="Kernel modules"
        actions={<StatusPill health={modulesOK ? "up" : "down"} label={modulesOK ? "loaded" : "missing"} />}
        note="rdma_rxe ships in linux-modules-extra, which the Ubuntu cloud image does not install by default."
      >
        <table className="table">
          <thead>
            <tr>
              <th>Module</th>
              <th>Required</th>
              <th className="num">Size</th>
              <th className="num">Used by</th>
              <th>State</th>
            </tr>
          </thead>
          <tbody>
            {fabric.modules.map((m) => (
              <tr key={m.name}>
                <td className="mono">{m.name}</td>
                <td className="small muted">{m.required ? "yes" : "optional"}</td>
                <td className="num">{m.size ? `${(m.size / 1024).toFixed(0)} KB` : "—"}</td>
                <td className="num">{m.loaded ? m.usedBy : "—"}</td>
                <td>
                  <StatusPill
                    health={m.loaded ? "up" : m.required ? "down" : "degraded"}
                    label={m.loaded ? "loaded" : "not loaded"}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>

      <Panel
        title="Sysctls"
        actions={<StatusPill health={sysctlsOK ? "up" : "down"} label={sysctlsOK ? "correct" : "wrong"} />}
        note="RoCE between endpoints that are all local to one machine is silently dropped without these."
      >
        <table className="table">
          <thead>
            <tr>
              <th>Key</th>
              <th>Value</th>
              <th>Expected</th>
              <th>State</th>
            </tr>
          </thead>
          <tbody>
            {fabric.sysctls.map((s) => (
              <tr key={s.key}>
                <td className="mono small">{s.key}</td>
                <td className="mono">{s.value || "—"}</td>
                <td className="mono muted">{s.expected}</td>
                <td>
                  <StatusPill health={s.ok ? "up" : "down"} label={s.ok ? "ok" : "wrong"} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>

      <Panel title="Containers">
        <table className="table">
          <thead>
            <tr>
              <th>Container</th>
              <th>Status</th>
              <th>Device</th>
              <th>Port</th>
              <th>Health</th>
            </tr>
          </thead>
          <tbody>
            {fabric.endpoints.map((ep) => (
              <tr key={ep.name}>
                <td className="mono">{ep.name}</td>
                <td className="small">{ep.containerStatus || <span className="muted">not running</span>}</td>
                <td className="mono small">{ep.rxeDev}</td>
                <td className="small">{ep.portState || <span className="muted">—</span>}</td>
                <td>
                  <StatusPill health={ep.health} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  );
}
