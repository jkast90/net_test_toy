/**
 * BGP React Hook
 * Custom hook for BGP operations (routes) across multiple clients
 */

import { useState, useCallback } from "react";
import { useAppSelector } from "../store/hooks";
import { selectAllEnabledDaemons } from "../store/connectionSelectors";
import { fetchAggregatedRoutes, type AggregatedRoute } from "../services/multiClientBgpApi";

export const useBGP = () => {
  const enabledDaemons = useAppSelector(selectAllEnabledDaemons);

  // State
  const [routes, setRoutes] = useState<AggregatedRoute[]>([]);
  const [isLoadingRoutes, setIsLoadingRoutes] = useState(false);
  const [routesError, setRoutesError] = useState<string | null>(null);

  // Fetch routes from all enabled BGP daemons
  const loadRoutes = useCallback(async () => {
    if (enabledDaemons.length === 0) {
      setRoutes([]);
      return { success: true, data: [] };
    }

    setIsLoadingRoutes(true);
    setRoutesError(null);

    try {
      const data = await fetchAggregatedRoutes(enabledDaemons);
      setRoutes(data);
      return { success: true, data };
    } catch (err) {
      const errorMessage = err instanceof Error ? err.message : "Failed to fetch routes";
      setRoutesError(errorMessage);
      setRoutes([]);
      return { success: false, error: errorMessage };
    } finally {
      setIsLoadingRoutes(false);
    }
  }, [enabledDaemons]);

  // Clear errors
  const clearRoutesError = useCallback(() => {
    setRoutesError(null);
  }, []);

  const clearAllErrors = useCallback(() => {
    setRoutesError(null);
  }, []);

  return {
    // State
    routes,
    isLoadingRoutes,
    isLoading: isLoadingRoutes,
    routesError,

    // Actions
    loadRoutes,
    clearRoutesError,
    clearAllErrors,
  };
};
