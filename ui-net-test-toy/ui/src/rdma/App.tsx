import "./styles/theme.css";
import "./styles/app.css";
import { useCallback, useMemo, useState, useSyncExternalStore } from "react";
import { applyTheme, getCurrentTheme, getOppositeTheme, isDarkTheme } from "../_common/utils/themeManager";
import type { RunState } from "./types";
import { useFabric } from "./hooks/useFabric";
import { Banner, StatusPill } from "./components/ui";
import { Topology } from "./components/Topology";
import { FabricView } from "./views/FabricView";
import { BenchView } from "./views/BenchView";
import { ImpairView } from "./views/ImpairView";
import { StatusView } from "./views/StatusView";
import { CountersView } from "./views/CountersView";
import { CongestionView } from "./views/CongestionView";
import { RouterView } from "./views/RouterView";
import { LoadView } from "./views/LoadView";
import { ChaosView } from "./views/ChaosView";
import { TuneView } from "./views/TuneView";

type Tab = "fabric" | "router" | "bench" | "load" | "impair" | "counters" | "congestion" | "chaos" | "tune" | "status";

// Ordered as the lab is meant to be walked: see the fabric, measure it,
// put it under load, break it, then watch the counters explain why.
const TABS: { id: Tab; label: string }[] = [
  { id: "fabric", label: "Fabric" },
  { id: "router", label: "Router" },
  { id: "bench", label: "Benchmarks" },
  { id: "load", label: "Load" },
  { id: "impair", label: "Impairment" },
  { id: "counters", label: "Counters" },
  { id: "congestion", label: "Congestion" },
  { id: "chaos", label: "Chaos" },
  { id: "tune", label: "Tuning" },
  { id: "status", label: "Status" },
];

const IDLE: RunState = { running: false, senders: [], receiver: null };

function subscribeTheme(onChange: () => void) {
  window.addEventListener("themeChanged", onChange);
  return () => window.removeEventListener("themeChanged", onChange);
}

export default function RDMALab() {
  const [tab, setTab] = useState<Tab>("fabric");
  const [activities, setActivities] = useState({ fabric: IDLE, bench: IDLE, tune: IDLE });
  const setFabricRun = useCallback((state: RunState) => setActivities((prev) => ({ ...prev, fabric: state })), []);
  const setBenchRun = useCallback((state: RunState) => setActivities((prev) => ({ ...prev, bench: state })), []);
  const setTuneRun = useCallback((state: RunState) => setActivities((prev) => ({ ...prev, tune: state })), []);
  const activeTab = (["fabric", "bench", "tune"] as const).find((key) => activities[key].running);
  const run = activeTab ? activities[activeTab] : IDLE;
  const appTheme = useSyncExternalStore(subscribeTheme, getCurrentTheme);
  const theme = isDarkTheme(appTheme) ? "dark" : "light";

  // Polling pauses during a run: collecting state shells into every
  // container, which would contend with the benchmark being measured.
  const { fabric, error, loading, refresh } = useFabric(5000, run.running);

  const toggleTheme = useCallback(() => {
    applyTheme(getOppositeTheme(getCurrentTheme()));
  }, []);

  const senders = useMemo(() => new Set(run.senders), [run.senders]);

  return (
    <div className="rdma-workspace" data-theme={theme}>
      <div className="app">
        <header className="app-header">
          <div className="app-title">
            RDMA Lab
            <small>SoftRoCE over veth</small>
          </div>

          <nav className="tabs" role="tablist">
            {TABS.map((t) => (
              <button key={t.id} className="tab" role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}>
                {t.label}
              </button>
            ))}
          </nav>

          <div className="spacer" />

          {fabric && <StatusPill health={fabric.health} />}
          {run.running && (
            <button className="btn" onClick={() => setTab(activeTab ?? "bench")}>
              Experiment running — show controls
            </button>
          )}
          <button className="btn" onClick={() => void refresh()} disabled={run.running}>
            Refresh
          </button>
          <button className="btn" onClick={toggleTheme} aria-label="Toggle theme">
            {theme === "dark" ? "Light" : "Dark"}
          </button>
        </header>

        <main className="app-body">
          {error && (
            <div style={{ marginBottom: 16 }}>
              <Banner kind="error">
                Cannot reach the lab agent: {error}. Configure the RDMA agent with <code>make rdma-provision</code> and
                set <code>RDMA_API_URL</code> on the UI server.
              </Banner>
            </div>
          )}

          {!fabric && loading && <div className="empty">Loading lab state…</div>}
          {!fabric && !loading && !error && <div className="empty">No lab state available.</div>}

          {fabric && (
            <>
              {/* While a run is in flight the diagram shows it, whichever tab
                is open — that is the moment the picture is most useful. */}
              {run.running && tab !== "fabric" && (
                <section className="panel" style={{ marginBottom: 16 }}>
                  <div className="panel-body">
                    <Topology
                      fabric={fabric}
                      selected={null}
                      onSelect={() => {}}
                      activeSenders={senders}
                      activeReceiver={run.receiver}
                    />
                  </div>
                </section>
              )}

              <div hidden={tab !== "fabric"}>
                <FabricView fabric={fabric} onChanged={refresh} onRunStateChange={setFabricRun} />
              </div>
              {tab === "router" && <RouterView />}
              <div hidden={tab !== "bench"}>
                <BenchView fabric={fabric} onRunStateChange={setBenchRun} />
              </div>
              {tab === "load" && <LoadView fabric={fabric} />}
              {tab === "impair" && <ImpairView fabric={fabric} onChanged={() => void refresh()} />}
              {tab === "counters" && <CountersView fabric={fabric} />}
              {tab === "congestion" && <CongestionView />}
              {tab === "chaos" && <ChaosView fabric={fabric} />}
              <div hidden={tab !== "tune"}>
                <TuneView fabric={fabric} onRunStateChange={setTuneRun} />
              </div>
              {tab === "status" && <StatusView fabric={fabric} />}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
