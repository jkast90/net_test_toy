/**
 * Routes Hook
 * Hook for fetching and managing BGP routes
 */

import { useState, useCallback, useEffect } from "react";
import { fetchAggregatedRoutes, type AggregatedRoute, type ClientDaemonPair } from "../services/multiClientBgpApi";

interface RoutesResult {
  /** The targets this result was fetched for */
  targets: ClientDaemonPair[];
  routes: AggregatedRoute[];
  error: string | null;
}

async function loadRoutes(targets: ClientDaemonPair[]): Promise<RoutesResult> {
  if (targets.length === 0) {
    return { targets, routes: [], error: null };
  }

  try {
    return { targets, routes: await fetchAggregatedRoutes(targets), error: null };
  } catch (err) {
    const message = err instanceof Error && err.message ? err.message : "Failed to fetch routes";
    return { targets, routes: [], error: message };
  }
}

/**
 * Hook for fetching BGP routes
 */
export const useRoutes = (targets: ClientDaemonPair[], autoFetch: boolean = true) => {
  const [result, setResult] = useState<RoutesResult | null>(null);
  const [manualLoading, setManualLoading] = useState(false);

  const fetchRoutes = useCallback(async () => {
    if (targets.length === 0) {
      setResult({ targets, routes: [], error: null });
      return;
    }

    setManualLoading(true);
    try {
      setResult(await loadRoutes(targets));
    } finally {
      setManualLoading(false);
    }
  }, [targets]);

  // Auto-fetch on mount and when targets change
  useEffect(() => {
    if (!autoFetch) return;

    let cancelled = false;
    void loadRoutes(targets).then((next) => {
      if (!cancelled) setResult(next);
    });
    return () => {
      cancelled = true;
    };
  }, [targets, autoFetch]);

  const hasEmptyTargets = targets.length === 0;
  const routes = hasEmptyTargets || !result ? [] : result.routes;
  const error = hasEmptyTargets || !result ? null : result.error;
  const loading = manualLoading || (autoFetch && !hasEmptyTargets && result?.targets !== targets);

  return {
    routes,
    loading,
    error,
    fetchRoutes,
    refetch: fetchRoutes,
  };
};
