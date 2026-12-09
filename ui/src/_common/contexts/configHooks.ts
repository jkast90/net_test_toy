import { useContext } from "react";
import { ConfigContext } from "./configContextValue";

export function useConfig() {
  const context = useContext(ConfigContext);
  if (context === undefined) {
    throw new Error("useConfig must be used within a ConfigProvider");
  }
  return context;
}

// Convenience hooks
export function useContainerManager() {
  const { selectedContainerManager } = useConfig();
  // Return the selected Container Manager object which has { id, name, url }
  return selectedContainerManager;
}

export function useContainerManagers() {
  const {
    containerManagers,
    addContainerManager,
    updateContainerManager,
    removeContainerManager,
    selectContainerManager,
  } = useConfig();
  return {
    containerManagers,
    addContainerManager,
    updateContainerManager,
    removeContainerManager,
    selectContainerManager,
  };
}

export function useMonitoring() {
  const { config } = useConfig();
  return config?.monitoring;
}

export function useDaemons() {
  const { config } = useConfig();
  return config?.daemons || [];
}

export function useDaemon(name: string) {
  const daemons = useDaemons();
  return daemons.find((d) => d.name === name);
}

export function useHosts() {
  const { config } = useConfig();
  return config?.hosts || [];
}

export function useHost(name: string) {
  const hosts = useHosts();
  return hosts.find((h) => h.name === name);
}
