/**
 * Neighbor Hooks
 * React hooks for BGP neighbor operations
 */

import { useCallback } from "react";
import { useAppDispatch, useAppSelector } from "../store/hooks";
import { fetchNeighbors, deleteNeighbor, clearNeighbors, clearError } from "../store/slices/neighborSlice";
import {
  selectNeighbors,
  selectNeighborsLoading,
  selectNeighborsError,
  selectNeighborsLastFetch,
} from "../store/neighborSelectors";
import type { ClientDaemonPair } from "../services/multiClientBgpApi";

/**
 * Main neighbor hook - provides access to neighbor state
 */
export const useNeighbors = () => {
  const neighbors = useAppSelector(selectNeighbors);
  const loading = useAppSelector(selectNeighborsLoading);
  const error = useAppSelector(selectNeighborsError);
  const lastFetch = useAppSelector(selectNeighborsLastFetch);

  return {
    neighbors,
    loading,
    error,
    lastFetch,
  };
};

/**
 * Neighbor operations hook
 */
export const useNeighborOperations = () => {
  const dispatch = useAppDispatch();

  const loadNeighbors = useCallback(
    (targets: ClientDaemonPair[]) => {
      return dispatch(fetchNeighbors(targets));
    },
    [dispatch],
  );

  const removeNeighbor = useCallback(
    (target: ClientDaemonPair, neighborIp: string) => {
      return dispatch(deleteNeighbor({ target, neighborIp }));
    },
    [dispatch],
  );

  const clear = useCallback(() => {
    dispatch(clearNeighbors());
  }, [dispatch]);

  const clearErrorMessage = useCallback(() => {
    dispatch(clearError());
  }, [dispatch]);

  return {
    loadNeighbors,
    removeNeighbor,
    clear,
    clearErrorMessage,
  };
};
