/**
 * BMP Monitor Pane Configurations Hook
 * Extracts the availablePanes configuration from BMPMonitor.tsx
 */

import { type PaneConfig } from "../../_common/components";
import {
  BMPPeersPane,
  BMPFlowSpecRulesPane,
  BMPConfigurationPane,
  BMPStatisticsPane,
  BMPRoutesPane,
} from "../components/BMPMonitor";
import { ActiveFlowSpecMitigationsPane } from "../components/Builder";
import type { TriggeredEvent } from "../components/Builder/builderTypes";

type PaneProps<T extends (props: never) => unknown> = Parameters<T>[0];

export interface UseBMPMonitorPaneConfigsOptions {
  // Data
  targets: readonly unknown[];
  monitoringUrl: string | undefined;
  peers: PaneProps<typeof BMPPeersPane>["peers"];
  routes: PaneProps<typeof BMPRoutesPane>["routes"];
  flowSpecRules: PaneProps<typeof BMPFlowSpecRulesPane>["flowSpecRules"];
  statsSummary: PaneProps<typeof BMPStatisticsPane>["stats"];
  triggeredEvents: TriggeredEvent[];
  loading: {
    peers: boolean;
    routes: boolean;
    stats: boolean;
  };

  // State
  isConfiguring: boolean;
  configMessage: string | null;
  isDeletingRule: string | null;
  cancelingMitigation: string | null;

  // Callbacks
  onConfigure: () => void;
  onDeleteFlowSpecRule: PaneProps<typeof BMPFlowSpecRulesPane>["onDeleteRule"];
  onRuleAdded: () => void;
  onCancelMitigation: (event: TriggeredEvent) => void;
}

export const useBMPMonitorPaneConfigs = (options: UseBMPMonitorPaneConfigsOptions): PaneConfig[] => {
  const {
    targets,
    monitoringUrl,
    peers,
    routes,
    flowSpecRules,
    statsSummary,
    triggeredEvents,
    loading,
    isConfiguring,
    configMessage,
    isDeletingRule,
    cancelingMitigation,
    onConfigure,
    onDeleteFlowSpecRule,
    onRuleAdded,
    onCancelMitigation,
  } = options;

  return [
    {
      id: "bmp-config",
      title: "BMP Configuration",
      category: "Configuration",
      component: (
        <BMPConfigurationPane
          key="bmp-config"
          targetsCount={targets.length}
          monitoringConfigured={!!monitoringUrl}
          isConfiguring={isConfiguring}
          configMessage={configMessage}
          onConfigure={onConfigure}
        />
      ),
    },
    {
      id: "bmp-peers",
      title: "BMP Monitored Peers",
      category: "Monitoring",
      component: <BMPPeersPane key="bmp-peers" peers={peers} loading={loading.peers} />,
    },
    {
      id: "bmp-routes",
      title: "BMP Routes",
      category: "Monitoring",
      component: <BMPRoutesPane key="bmp-routes" routes={routes} loading={loading.routes} />,
    },
    {
      id: "flowspec-rules",
      title: "FlowSpec Rules",
      category: "FlowSpec",
      component: (
        <BMPFlowSpecRulesPane
          key="flowspec-rules"
          flowSpecRules={flowSpecRules}
          isDeletingRule={isDeletingRule}
          onDeleteRule={onDeleteFlowSpecRule}
          onRuleAdded={onRuleAdded}
        />
      ),
    },
    {
      id: "flowspec-mitigations",
      title: "Active FlowSpec Mitigations",
      category: "FlowSpec",
      component: (
        <ActiveFlowSpecMitigationsPane
          key="flowspec-mitigations"
          triggeredEvents={triggeredEvents}
          loading={false}
          cancelingMitigation={cancelingMitigation}
          onCancelMitigation={onCancelMitigation}
        />
      ),
    },
    {
      id: "bmp-stats",
      title: "BMP Statistics",
      category: "Monitoring",
      component: <BMPStatisticsPane key="bmp-stats" stats={statsSummary} loading={loading.stats} />,
    },
  ];
};
