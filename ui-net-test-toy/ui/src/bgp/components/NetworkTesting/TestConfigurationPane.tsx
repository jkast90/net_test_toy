/**
 * Test Configuration Pane Component
 * Main form for configuring and running network tests
 */

import React, { type Dispatch, type SetStateAction } from "react";
import Card from "../../../_common/components/Card";
import { Button, SelectField, Alert } from "../../../_common/components/ui";
import {
  PingParametersForm,
  TracerouteParametersForm,
  IperfParametersForm,
  HpingParametersForm,
  CurlParametersForm,
} from "./index";
import styles from "../../pages/NetworkTesting.module.css";
import { getAllIPs } from "../../../_common/utils/networkUtils";
import type {
  PingParams,
  TraceParams,
  IperfParams,
  HpingParams,
  CurlParams,
} from "../../../_common/hooks/useNetworkTestingParams";
import type { HostConfig } from "../../../_common/services/configService";
import type { TestParameters } from "../../../_common/services/networkTestingService";

type StateSetter<T> = Dispatch<SetStateAction<T>>;

interface TestConfigurationPaneProps {
  // Selection state
  selectedSourceIP: string;
  selectedTargetIP: string;
  selectedSourceHost: string;
  selectedTool: TestParameters["tool"];

  // Tool parameters
  pingParams: PingParams;
  traceParams: TraceParams;
  iperfParams: IperfParams;
  hpingParams: HpingParams;
  curlParams: CurlParams;

  // Tool parameter setters
  setPingParams: StateSetter<PingParams>;
  setTraceParams: StateSetter<TraceParams>;
  setIperfParams: StateSetter<IperfParams>;
  setHpingParams: StateSetter<HpingParams>;
  setCurlParams: StateSetter<CurlParams>;

  // Actions
  onSourceIPChange: (ip: string) => void;
  onTargetIPChange: (ip: string) => void;
  onToolChange: (tool: TestParameters["tool"]) => void;
  onRunTest: () => void;
  onStopTest: () => void;
  onPresetApply: (preset: string) => void;

  // Data
  labHosts: HostConfig[];
  isRunning: boolean;
  isConfigured: boolean;
  error?: string | null;
}

export const TestConfigurationPane: React.FC<TestConfigurationPaneProps> = ({
  selectedSourceIP,
  selectedTargetIP,
  selectedSourceHost,
  selectedTool,
  pingParams,
  traceParams,
  iperfParams,
  hpingParams,
  curlParams,
  setPingParams,
  setTraceParams,
  setIperfParams,
  setHpingParams,
  setCurlParams,
  onSourceIPChange,
  onTargetIPChange,
  onToolChange,
  onRunTest,
  onStopTest,
  onPresetApply,
  labHosts,
  isRunning,
  isConfigured,
  error,
}) => {
  return (
    <Card>
      <h2 style={{ marginTop: 0 }}>Test Configuration</h2>

      {/* Source and Target Selection */}
      <div className={styles.formGrid2}>
        <SelectField
          label="Source IP"
          value={selectedSourceIP}
          onChange={(e) => onSourceIPChange(e.target.value)}
          options={labHosts.flatMap((host) =>
            getAllIPs(host).map(({ ip, label }) => ({
              value: ip,
              label: `${host.name} - ${label}`,
            })),
          )}
        />

        <SelectField
          label="Target IP"
          value={selectedTargetIP}
          onChange={(e) => onTargetIPChange(e.target.value)}
          options={labHosts
            .filter((host) => host.name !== selectedSourceHost)
            .flatMap((host) =>
              getAllIPs(host).map(({ ip, label }) => ({
                value: ip,
                label: `${host.name} - ${label}`,
              })),
            )}
        />
      </div>

      {/* Tool Selection */}
      <SelectField
        label="Tool"
        value={selectedTool}
        onChange={(e) => onToolChange(e.target.value as TestParameters["tool"])}
        options={[
          { value: "ping", label: "Ping - ICMP echo test" },
          { value: "traceroute", label: "Traceroute - Path discovery" },
          { value: "iperf", label: "iPerf - Bandwidth test" },
          { value: "hping", label: "hping - Advanced packet crafting" },
          { value: "curl", label: "cURL - HTTP traffic generator" },
        ]}
      />

      {/* Tool-specific parameters */}
      {selectedTool === "ping" && (
        <PingParametersForm
          count={pingParams.count}
          interval={pingParams.interval}
          size={pingParams.size}
          flood={pingParams.flood}
          verbose={pingParams.verbose}
          onCountChange={(count) => setPingParams((prev) => ({ ...prev, count }))}
          onIntervalChange={(interval) => setPingParams((prev) => ({ ...prev, interval }))}
          onSizeChange={(size) => setPingParams((prev) => ({ ...prev, size }))}
          onFloodChange={(flood) => setPingParams((prev) => ({ ...prev, flood }))}
          onVerboseChange={(verbose) => setPingParams((prev) => ({ ...prev, verbose }))}
        />
      )}

      {selectedTool === "traceroute" && (
        <TracerouteParametersForm
          maxHops={traceParams.maxHops}
          onMaxHopsChange={(maxHops) => setTraceParams((prev) => ({ ...prev, maxHops }))}
        />
      )}

      {selectedTool === "iperf" && (
        <IperfParametersForm
          duration={iperfParams.duration}
          protocol={iperfParams.protocol}
          port={iperfParams.port}
          onDurationChange={(duration) => setIperfParams((prev) => ({ ...prev, duration }))}
          onProtocolChange={(protocol) => setIperfParams((prev) => ({ ...prev, protocol }))}
          onPortChange={(port) => setIperfParams((prev) => ({ ...prev, port }))}
        />
      )}

      {selectedTool === "hping" && (
        <HpingParametersForm
          protocol={hpingParams.protocol}
          count={hpingParams.count}
          flood={hpingParams.flood}
          verbose={hpingParams.verbose}
          frag={hpingParams.frag}
          syn={hpingParams.syn}
          ttl={hpingParams.ttl}
          interval={hpingParams.interval}
          data={hpingParams.data}
          randSource={hpingParams.randSource}
          sourcePort={hpingParams.sourcePort}
          destPort={hpingParams.destPort}
          firewallId={hpingParams.firewallId}
          preset={hpingParams.preset}
          onProtocolChange={(protocol) => setHpingParams((prev) => ({ ...prev, protocol }))}
          onCountChange={(count) => setHpingParams((prev) => ({ ...prev, count }))}
          onFloodChange={(flood) => setHpingParams((prev) => ({ ...prev, flood }))}
          onVerboseChange={(verbose) => setHpingParams((prev) => ({ ...prev, verbose }))}
          onFragChange={(frag) => setHpingParams((prev) => ({ ...prev, frag }))}
          onSynChange={(syn) => setHpingParams((prev) => ({ ...prev, syn }))}
          onTtlChange={(ttl) => setHpingParams((prev) => ({ ...prev, ttl }))}
          onIntervalChange={(interval) => setHpingParams((prev) => ({ ...prev, interval }))}
          onDataChange={(data) => setHpingParams((prev) => ({ ...prev, data }))}
          onRandSourceChange={(randSource) => setHpingParams((prev) => ({ ...prev, randSource }))}
          onSourcePortChange={(sourcePort) => setHpingParams((prev) => ({ ...prev, sourcePort }))}
          onDestPortChange={(destPort) => setHpingParams((prev) => ({ ...prev, destPort }))}
          onFirewallIdChange={(firewallId) => setHpingParams((prev) => ({ ...prev, firewallId }))}
          onPresetApply={onPresetApply}
        />
      )}

      {selectedTool === "curl" && (
        <CurlParametersForm
          method={curlParams.method}
          path={curlParams.path}
          count={curlParams.count}
          sleep={curlParams.sleep}
          curlInterface={curlParams.interface}
          resolve={curlParams.resolve}
          caCert={curlParams.caCert}
          header={curlParams.header}
          dataBinary={curlParams.dataBinary}
          verbose={curlParams.verbose}
          showHeaders={curlParams.showHeaders}
          veryVerbose={curlParams.veryVerbose}
          insecure={curlParams.insecure}
          onMethodChange={(method) => setCurlParams((prev) => ({ ...prev, method }))}
          onPathChange={(path) => setCurlParams((prev) => ({ ...prev, path }))}
          onCountChange={(count) => setCurlParams((prev) => ({ ...prev, count }))}
          onSleepChange={(sleep) => setCurlParams((prev) => ({ ...prev, sleep }))}
          onInterfaceChange={(curlInterface) => setCurlParams((prev) => ({ ...prev, interface: curlInterface }))}
          onResolveChange={(resolve) => setCurlParams((prev) => ({ ...prev, resolve }))}
          onCaCertChange={(caCert) => setCurlParams((prev) => ({ ...prev, caCert }))}
          onHeaderChange={(header) => setCurlParams((prev) => ({ ...prev, header }))}
          onDataBinaryChange={(dataBinary) => setCurlParams((prev) => ({ ...prev, dataBinary }))}
          onVerboseChange={(verbose) => setCurlParams((prev) => ({ ...prev, verbose }))}
          onShowHeadersChange={(showHeaders) => setCurlParams((prev) => ({ ...prev, showHeaders }))}
          onVeryVerboseChange={(veryVerbose) => setCurlParams((prev) => ({ ...prev, veryVerbose }))}
          onInsecureChange={(insecure) => setCurlParams((prev) => ({ ...prev, insecure }))}
        />
      )}

      {/* Action Buttons */}
      <div className={styles.actionButtons}>
        <Button
          onClick={onRunTest}
          disabled={isRunning || !isConfigured}
          style={{
            flex: 1,
            backgroundColor: isRunning ? "var(--border)" : "var(--btn-primary-bg)",
            color: "var(--btn-primary-text)",
            cursor: isRunning ? "not-allowed" : "pointer",
          }}
        >
          {isRunning ? "Running..." : "Run Test"}
        </Button>
        {isRunning && (
          <Button onClick={onStopTest} style={{ backgroundColor: "var(--error)" }}>
            Stop
          </Button>
        )}
      </div>

      {error && <Alert type="error" message={error} />}
    </Card>
  );
};
