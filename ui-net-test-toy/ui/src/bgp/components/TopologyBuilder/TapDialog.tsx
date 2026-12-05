/**
 * Tap Dialog Component
 * Create NetFlow taps on container interfaces
 */

import React, { useState, useEffect, useCallback, useMemo } from "react";
import { Button } from "../../../_common/components";
import BaseDialog from "../../../_common/components/ui/BaseDialog";
import buttonCss from "../../../_common/styles/Button.module.css";
import formCss from "../../../_common/styles/forms.module.css";
import type { TopologyDetails } from "../../../_common/services/topology/types";
import { tapService, TapInfo } from "../../services/tapService";

/** An interface as the topology data or the app config lists it. */
interface InterfaceLike {
  name?: string;
  network?: string;
}

/** A running container (daemon or host) as the app config lists it. */
interface ContainerConfig {
  name: string;
  status: string;
  type?: string;
  interfaces?: InterfaceLike[];
  networks?: Array<{ name: string } | string>;
}

interface TapDialogProps {
  isOpen: boolean;
  onClose: () => void;
  containerManagerUrl: string;
  appConfig: { daemons?: ContainerConfig[]; hosts?: ContainerConfig[] } | null;
  topologyDetails?: TopologyDetails | null;
  topologyName?: string | null;
  onTapCreated?: () => void;
  preselectedContainer?: string | null;
}

interface InterfaceOption {
  containerInterface: string;
  displayName: string;
}

const toInterfaceOptions = (interfaces: InterfaceLike[]): InterfaceOption[] =>
  interfaces
    .map((iface, index) => ({
      containerInterface: iface.name || `eth${index}`,
      displayName: iface.network || iface.name || `eth${index}`,
    }))
    .filter((iface) => iface.containerInterface && iface.containerInterface.trim() !== "");

/**
 * Interfaces of a container: from the topology data first (preferred source), then the app config,
 * finally inferred from the container's networks.
 */
const findInterfaces = (
  container: string,
  topologyDetails: TopologyDetails | null | undefined,
  allContainers: ContainerConfig[],
): InterfaceOption[] => {
  let interfaces: InterfaceOption[] = [];

  if (topologyDetails) {
    // Check if it's a daemon
    const daemon = topologyDetails.daemons?.find((d) => d.name === container);
    if (daemon && Array.isArray(daemon.interfaces)) {
      interfaces = toInterfaceOptions(daemon.interfaces);
    }

    // If not found in daemons, check hosts
    if (interfaces.length === 0) {
      const host = topologyDetails.hosts?.find((h) => h.name === container);
      if (host && Array.isArray(host.interfaces)) {
        interfaces = toInterfaceOptions(host.interfaces);
      }
    }
  }

  // Fallback to appConfig if topology data doesn't have interfaces
  if (interfaces.length === 0) {
    const containerInfo = allContainers.find((c) => c.name === container);
    if (containerInfo) {
      if (Array.isArray(containerInfo.interfaces)) {
        interfaces = toInterfaceOptions(containerInfo.interfaces);
      }

      // Final fallback: infer from networks array
      if (interfaces.length === 0 && Array.isArray(containerInfo.networks)) {
        interfaces = containerInfo.networks.map((network, index) => ({
          containerInterface: `eth${index}`,
          displayName: typeof network === "string" ? network : network.name || `eth${index}`,
        }));
      }
    }
  }

  return interfaces;
};

const fetchTaps = async (containerManagerUrl: string): Promise<TapInfo[] | null> => {
  const result = await tapService.listTaps(containerManagerUrl);
  return result.success && result.taps ? result.taps : null;
};

export const TapDialog: React.FC<TapDialogProps> = ({
  isOpen,
  onClose,
  containerManagerUrl,
  appConfig,
  topologyDetails,
  topologyName,
  onTapCreated,
  preselectedContainer,
}) => {
  const [containerName, setContainerName] = useState("");
  const [selectedInterface, setInterface] = useState("");
  const [netflowVersion, setNetflowVersion] = useState(5);
  const [existingTaps, setExistingTaps] = useState<TapInfo[]>([]);
  const [isLoading, setIsLoading] = useState(false);

  // Get list of all running containers (daemons + hosts)
  const allContainers = useMemo(
    () => [
      ...(appConfig?.daemons || []).filter((d) => d.status === "running"),
      ...(appConfig?.hosts || []).filter((h) => h.status === "running"),
    ],
    [appConfig],
  );

  // Interfaces of the selected container
  const availableInterfaces = useMemo(
    () => (containerName ? findInterfaces(containerName, topologyDetails, allContainers) : []),
    [containerName, topologyDetails, allContainers],
  );

  // The chosen interface, falling back to the first one available (auto-select)
  const interface_ = availableInterfaces.some((iface) => iface.containerInterface === selectedInterface)
    ? selectedInterface
    : (availableInterfaces[0]?.containerInterface ?? "");

  // Select the preselected container whenever the dialog opens (or the preselection changes while open)
  const [seenOpen, setSeenOpen] = useState(false);
  const [seenPreselected, setSeenPreselected] = useState<string | null | undefined>(undefined);
  if (isOpen && (!seenOpen || seenPreselected !== preselectedContainer)) {
    setSeenOpen(true);
    setSeenPreselected(preselectedContainer);
    if (preselectedContainer) {
      setContainerName(preselectedContainer);
    }
  } else if (!isOpen && seenOpen) {
    setSeenOpen(false);
  }

  const loadTaps = useCallback(async () => {
    const taps = await fetchTaps(containerManagerUrl);
    if (taps) {
      setExistingTaps(taps);
    }
  }, [containerManagerUrl]);

  // Load existing taps whenever the dialog opens
  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    fetchTaps(containerManagerUrl).then((taps) => {
      if (!cancelled && taps) {
        setExistingTaps(taps);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [isOpen, containerManagerUrl]);

  const handleCreate = async () => {
    if (!containerName || !interface_) {
      alert("Please select a container and interface");
      return;
    }

    setIsLoading(true);

    try {
      const result = await tapService.createTap(containerManagerUrl, {
        container_name: containerName,
        interface: interface_,
        netflow_version: netflowVersion,
        topology_name: topologyName || undefined,
      });

      if (result.success) {
        alert(`Tap created successfully: ${result.data?.tap_name}`);
        setContainerName("");
        setInterface("");
        setNetflowVersion(5);
        await loadTaps();
        onTapCreated?.();
      } else {
        alert(`Failed to create tap: ${result.error}`);
      }
    } catch (error) {
      alert(`Error creating tap: ${error}`);
    } finally {
      setIsLoading(false);
    }
  };

  const handleDelete = async (tap: TapInfo) => {
    if (!confirm(`Delete tap ${tap.tap_name}?`)) {
      return;
    }

    try {
      const result = await tapService.deleteTap(containerManagerUrl, tap.target_container, tap.target_interface);

      if (result.success) {
        alert("Tap deleted successfully");
        await loadTaps();
        onTapCreated?.();
      } else {
        alert(`Failed to delete tap: ${result.error}`);
      }
    } catch (error) {
      alert(`Error deleting tap: ${error}`);
    }
  };

  return (
    <BaseDialog open={isOpen} onClose={onClose}>
      <div style={{ padding: "1.5rem", display: "flex", flexDirection: "column", gap: "1.5rem" }}>
        <h2 style={{ marginTop: 0, marginBottom: "1rem" }}>NetFlow Tap Manager</h2>

        {/* Create Tap Section */}
        <div>
          <h3 style={{ marginTop: 0, marginBottom: "1rem", fontSize: "1rem" }}>Create New Tap</h3>
          <div className={formCss.formGrid}>
            <div className={formCss.formGroup}>
              <label className={formCss.label}>Container</label>
              <select
                className={formCss.input}
                value={containerName}
                onChange={(e) => setContainerName(e.target.value)}
                disabled={isLoading}
              >
                <option value="">Select container...</option>
                {allContainers.map((container) => (
                  <option key={container.name} value={container.name}>
                    {container.name} ({container.type || "host"})
                  </option>
                ))}
              </select>
            </div>

            <div className={formCss.formGroup}>
              <label className={formCss.label}>Interface</label>
              <select
                className={formCss.input}
                value={interface_}
                onChange={(e) => setInterface(e.target.value)}
                disabled={isLoading || !containerName || availableInterfaces.length === 0}
              >
                <option value="">Select interface...</option>
                {availableInterfaces.map((iface) => (
                  <option key={iface.containerInterface} value={iface.containerInterface}>
                    {iface.displayName} ({iface.containerInterface})
                  </option>
                ))}
              </select>
              {containerName && availableInterfaces.length === 0 && (
                <small style={{ color: "var(--text-muted)", fontSize: "0.75rem" }}>
                  No interfaces found for this container
                </small>
              )}
            </div>

            <div className={formCss.formGroup}>
              <label className={formCss.label}>NetFlow Version</label>
              <select
                className={formCss.input}
                value={netflowVersion}
                onChange={(e) => setNetflowVersion(parseInt(e.target.value))}
                disabled={isLoading}
              >
                <option value={5}>NetFlow v5</option>
                <option value={9}>NetFlow v9 (IPFIX)</option>
              </select>
            </div>
          </div>

          <div style={{ marginTop: "1rem" }}>
            <Button
              onClick={handleCreate}
              disabled={isLoading || !containerName || !interface_}
              className={buttonCss.buttonPrimary}
            >
              {isLoading ? "Creating..." : "Create Tap"}
            </Button>
          </div>
        </div>

        {/* Existing Taps Section */}
        <div>
          <h3 style={{ marginTop: 0, marginBottom: "1rem", fontSize: "1rem" }}>
            Existing Taps ({existingTaps.length})
          </h3>
          {existingTaps.length === 0 ? (
            <div
              style={{
                padding: "2rem",
                textAlign: "center",
                color: "var(--text-muted)",
                backgroundColor: "var(--background-secondary)",
                borderRadius: "4px",
              }}
            >
              No taps created yet
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
              {existingTaps.map((tap) => (
                <div
                  key={tap.tap_name}
                  style={{
                    padding: "0.75rem",
                    backgroundColor: "var(--background-secondary)",
                    borderRadius: "4px",
                    border: "1px solid var(--border)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600, fontSize: "0.875rem" }}>📡 {tap.tap_name}</div>
                    <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: "0.25rem" }}>
                      {tap.target_container} → {tap.target_interface}
                    </div>
                    <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>Status: {tap.status}</div>
                  </div>
                  <Button
                    onClick={() => handleDelete(tap)}
                    className={buttonCss.buttonDelete}
                    style={{ padding: "0.25rem 0.5rem", fontSize: "0.75rem" }}
                  >
                    Delete
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </BaseDialog>
  );
};
