import { useEffect } from "react";
import { useAppDispatch } from "../store/hooks";
import { syncLocalDaemons } from "../store/connectionSlice";
import { useContainerManagers } from "../contexts/configHooks";
import { labManagerService } from "../services/labManager/labManagerService";

/**
 * Hook to auto-discover local daemons from the Container Manager(s)
 * Polls every 10 seconds to keep the client list in sync with running daemons
 * Fetches from every Container Manager (the auto-detected one at :5010 and any added by hand); they are always enabled
 */
export function useLocalDaemonDiscovery() {
  const dispatch = useAppDispatch();
  const { containerManagers } = useContainerManagers();

  useEffect(() => {
    const syncDaemons = async () => {
      try {
        if (containerManagers.length === 0) {
          console.log("[useLocalDaemonDiscovery] No Container Managers found");
          dispatch(syncLocalDaemons([]));
          return;
        }

        // Fetch the daemons of every Container Manager
        const results = await labManagerService.getLabDataFromHosts(
          containerManagers.map((cm) => ({ id: cm.id, url: cm.url, enabled: true })),
        );

        // Combine all daemons from successful results
        const allDaemons = results
          .filter((result) => result.status === "connected")
          .flatMap((result) => {
            const manager = containerManagers.find((cm) => cm.id === result.hostId);
            return result.daemons.map((daemon) => ({
              name: daemon.name,
              daemon_type: daemon.daemon_type,
              status: daemon.status,
              baseUrl: `${manager?.url ?? ""}/proxy/${daemon.name}`,
            }));
          });

        dispatch(syncLocalDaemons(allDaemons));
      } catch (err) {
        console.error("[useLocalDaemonDiscovery] Error syncing daemons:", err);
        dispatch(syncLocalDaemons([]));
      }
    };

    // Initial sync on mount
    syncDaemons();

    // Re-sync every 10 seconds
    const interval = setInterval(syncDaemons, 10000);

    return () => clearInterval(interval);
  }, [dispatch, containerManagers]);
}
