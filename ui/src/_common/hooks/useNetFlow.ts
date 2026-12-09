/**
 * NetFlow React Hooks
 * Custom hooks for NetFlow data collection and analysis operations
 */

import { useEffect, useRef, useCallback, useState } from "react";
import { useAsyncMutation } from "./useAsyncMutation";
import { netflowConfigService } from "../services/netflowConfigService";
import { useAppDispatch, useAppSelector } from "../store/hooks";
import {
  fetchNetFlowData,
  fetchNetFlowRecords,
  fetchNetFlowStats,
  fetchNetFlowExporters,
  fetchNetFlowAlerts,
  fetchNetFlowAnalysis,
  fetchNetFlowTimeSeries,
  fetchNetFlowCollectorConfig,
  startNetFlowCollector,
  stopNetFlowCollector,
  updateNetFlowCollectorConfig,
  clearNetFlowData,
  createNetFlowAlert,
  updateNetFlowAlert,
  deleteNetFlowAlert,
  testNetFlowAlert,
  exportNetFlowData,
  fetchMultiClientNetFlowData,
  fetchAggregatedNetFlowAnalysis,
  addNetFlowRecord,
  setSelectedExporter,
  setFilter,
  setAggregation,
  setWebSocketConnected,
  setStreamingEnabled,
  clearStreamBuffer,
  setMaxBufferSize,
  setPollInterval,
  clearErrors,
  resetNetFlowState,
} from "../store/slices/netflowSlice";
import type { NetFlowConfig } from "../services/netflowConfigService";
import { netflowService } from "../services/netflow/netflowService";
import { RootState } from "../store/store";
import {
  NetFlowRecord,
  NetFlowAlert,
  NetFlowCollectorConfig,
  NetFlowFilter,
  NetFlowAggregation,
} from "../services/netflow/types";

/**
 * Main NetFlow hook - provides access to NetFlow state and operations
 */
export const useNetFlow = () => {
  const dispatch = useAppDispatch();
  const netflowState = useAppSelector((state: RootState) => state.netflow);

  // Queries
  const loadNetFlowData = useCallback(
    (clientUrl?: string, filter?: NetFlowFilter) => {
      return dispatch(fetchNetFlowData({ clientUrl, filter }));
    },
    [dispatch],
  );

  const loadRecords = useCallback(
    (filter?: NetFlowFilter, clientUrl?: string) => {
      return dispatch(fetchNetFlowRecords({ filter, clientUrl }));
    },
    [dispatch],
  );

  const loadStats = useCallback(
    (clientUrl?: string) => {
      return dispatch(fetchNetFlowStats(clientUrl));
    },
    [dispatch],
  );

  const loadExporters = useCallback(
    (clientUrl?: string) => {
      return dispatch(fetchNetFlowExporters(clientUrl));
    },
    [dispatch],
  );

  const loadAlerts = useCallback(
    (clientUrl?: string) => {
      return dispatch(fetchNetFlowAlerts(clientUrl));
    },
    [dispatch],
  );

  const loadAnalysis = useCallback(
    (aggregation?: NetFlowAggregation, filter?: NetFlowFilter, clientUrl?: string) => {
      return dispatch(fetchNetFlowAnalysis({ aggregation, filter, clientUrl }));
    },
    [dispatch],
  );

  const loadTimeSeries = useCallback(
    (interval?: string, duration?: string, clientUrl?: string) => {
      return dispatch(fetchNetFlowTimeSeries({ interval, duration, clientUrl }));
    },
    [dispatch],
  );

  const loadCollectorConfig = useCallback(
    (clientUrl?: string) => {
      return dispatch(fetchNetFlowCollectorConfig(clientUrl));
    },
    [dispatch],
  );

  const loadMultiClientData = useCallback(
    (clientUrls: string[], filter?: NetFlowFilter) => {
      return dispatch(fetchMultiClientNetFlowData({ clientUrls, filter }));
    },
    [dispatch],
  );

  const loadAggregatedAnalysis = useCallback(
    (clientUrls: string[], aggregation?: NetFlowAggregation, filter?: NetFlowFilter) => {
      return dispatch(fetchAggregatedNetFlowAnalysis({ clientUrls, aggregation, filter }));
    },
    [dispatch],
  );

  // Mutations
  const startCollector = useCallback(
    (config: Partial<NetFlowCollectorConfig>, clientUrl?: string) => {
      return dispatch(startNetFlowCollector({ config, clientUrl }));
    },
    [dispatch],
  );

  const stopCollector = useCallback(
    (clientUrl?: string) => {
      return dispatch(stopNetFlowCollector(clientUrl));
    },
    [dispatch],
  );

  const updateConfig = useCallback(
    (config: Partial<NetFlowCollectorConfig>, clientUrl?: string) => {
      return dispatch(updateNetFlowCollectorConfig({ config, clientUrl }));
    },
    [dispatch],
  );

  const clearData = useCallback(
    (clientUrl?: string) => {
      return dispatch(clearNetFlowData(clientUrl));
    },
    [dispatch],
  );

  const createAlert = useCallback(
    (
      alert: Omit<NetFlowAlert, "id" | "created_at" | "updated_at" | "last_triggered" | "trigger_count">,
      clientUrl?: string,
    ) => {
      return dispatch(createNetFlowAlert({ alert, clientUrl }));
    },
    [dispatch],
  );

  const updateAlert = useCallback(
    (alertId: string, updates: Partial<NetFlowAlert>, clientUrl?: string) => {
      return dispatch(updateNetFlowAlert({ alertId, updates, clientUrl }));
    },
    [dispatch],
  );

  const deleteAlert = useCallback(
    (alertId: string, clientUrl?: string) => {
      return dispatch(deleteNetFlowAlert({ alertId, clientUrl }));
    },
    [dispatch],
  );

  const testAlert = useCallback(
    (alertId: string, clientUrl?: string) => {
      return dispatch(testNetFlowAlert({ alertId, clientUrl }));
    },
    [dispatch],
  );

  const exportData = useCallback(
    (format: "csv" | "json" | "pcap", filter?: NetFlowFilter, clientUrl?: string) => {
      return dispatch(exportNetFlowData({ format, filter, clientUrl }));
    },
    [dispatch],
  );

  // UI Actions
  const selectExporter = useCallback(
    (exporterId: string | null) => {
      dispatch(setSelectedExporter(exporterId));
    },
    [dispatch],
  );

  const updateFilter = useCallback(
    (filter: NetFlowFilter) => {
      dispatch(setFilter(filter));
    },
    [dispatch],
  );

  const updateAggregation = useCallback(
    (aggregation: NetFlowAggregation | null) => {
      dispatch(setAggregation(aggregation));
    },
    [dispatch],
  );

  const enableStreaming = useCallback(
    (enabled: boolean) => {
      dispatch(setStreamingEnabled(enabled));
    },
    [dispatch],
  );

  const clearBuffer = useCallback(() => {
    dispatch(clearStreamBuffer());
  }, [dispatch]);

  const updateBufferSize = useCallback(
    (size: number) => {
      dispatch(setMaxBufferSize(size));
    },
    [dispatch],
  );

  const updatePollInterval = useCallback(
    (interval: number) => {
      dispatch(setPollInterval(interval));
    },
    [dispatch],
  );

  const clearAllErrors = useCallback(() => {
    dispatch(clearErrors());
  }, [dispatch]);

  const reset = useCallback(() => {
    dispatch(resetNetFlowState());
  }, [dispatch]);

  return {
    // State
    ...netflowState,

    // Queries
    loadNetFlowData,
    loadRecords,
    loadStats,
    loadExporters,
    loadAlerts,
    loadAnalysis,
    loadTimeSeries,
    loadCollectorConfig,
    loadMultiClientData,
    loadAggregatedAnalysis,

    // Mutations
    startCollector,
    stopCollector,
    updateConfig,
    clearData,
    createAlert,
    updateAlert,
    deleteAlert,
    testAlert,
    exportData,

    // UI Actions
    selectExporter,
    updateFilter,
    updateAggregation,
    enableStreaming,
    clearBuffer,
    updateBufferSize,
    updatePollInterval,
    clearAllErrors,
    reset,
  };
};

/**
 * Hook for NetFlow WebSocket streaming
 */
export const useNetFlowStream = (enabled: boolean = true, filter?: NetFlowFilter, clientUrl?: string) => {
  const dispatch = useAppDispatch();
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  const handleMessage = useCallback(
    (record: NetFlowRecord) => {
      dispatch(addNetFlowRecord(record));
    },
    [dispatch],
  );

  const connectRef = useRef<() => void>(() => {});

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      return;
    }

    wsRef.current = netflowService.connectWebSocket(clientUrl, handleMessage, filter);

    if (wsRef.current) {
      wsRef.current.onopen = () => {
        dispatch(setWebSocketConnected({ connected: true, url: clientUrl }));
        dispatch(setStreamingEnabled(true));
      };

      wsRef.current.onclose = () => {
        dispatch(setWebSocketConnected({ connected: false }));
        dispatch(setStreamingEnabled(false));

        // Attempt to reconnect after 5 seconds
        if (enabled) {
          reconnectTimeoutRef.current = setTimeout(() => {
            connectRef.current();
          }, 5000);
        }
      };
    }
  }, [clientUrl, enabled, filter, handleMessage, dispatch]);

  useEffect(() => {
    connectRef.current = connect;
  }, [connect]);

  const disconnect = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }

    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }

    dispatch(setWebSocketConnected({ connected: false }));
    dispatch(setStreamingEnabled(false));
  }, [dispatch]);

  useEffect(() => {
    if (enabled) {
      connect();
    } else {
      disconnect();
    }

    return () => {
      disconnect();
    };
  }, [enabled, connect, disconnect]);

  return {
    connect,
    disconnect,
  };
};

/**
 * Hook for NetFlow configuration operations
 * Handles configuration and automatic data refresh
 */
export const useNetFlowConfig = (clientUrl?: string) => {
  const dispatch = useAppDispatch();
  const [configMessage, setConfigMessage] = useState<string | null>(null);
  const messageTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Configure NetFlow on targets using useAsyncMutation for proper state management
  const {
    mutate: configureInternal,
    isLoading: isConfiguring,
    error: configError,
    reset: resetConfig,
  } = useAsyncMutation(
    async (params: { targets: Array<{ client: { baseUrl: string; name: string } }>; config: NetFlowConfig }) => {
      const { targets, config } = params;

      if (targets.length === 0) {
        throw new Error("No daemons selected");
      }

      const results = await netflowConfigService.configureNetFlowOnTargets(targets, config);
      const message = netflowConfigService.buildConfigurationMessage(results);

      return { results, message };
    },
    {
      onSuccess: (result) => {
        setConfigMessage(result.message);

        // Automatically refresh data after successful configuration
        dispatch(fetchNetFlowData({ clientUrl }));

        // Clear message after 5 seconds
        if (messageTimeoutRef.current) {
          clearTimeout(messageTimeoutRef.current);
        }
        messageTimeoutRef.current = setTimeout(() => {
          setConfigMessage(null);
        }, 5000);
      },
      onError: (error) => {
        setConfigMessage(`Configuration failed: ${error.message}`);

        // Clear message after 5 seconds
        if (messageTimeoutRef.current) {
          clearTimeout(messageTimeoutRef.current);
        }
        messageTimeoutRef.current = setTimeout(() => {
          setConfigMessage(null);
        }, 5000);
      },
    },
  );

  // Cleanup timeout on unmount
  useEffect(() => {
    return () => {
      if (messageTimeoutRef.current) {
        clearTimeout(messageTimeoutRef.current);
      }
    };
  }, []);

  const clearMessage = useCallback(() => {
    setConfigMessage(null);
    if (messageTimeoutRef.current) {
      clearTimeout(messageTimeoutRef.current);
      messageTimeoutRef.current = null;
    }
  }, []);

  // Manual refresh method for other use cases (initial load, polling, etc.)
  const refreshData = useCallback(
    (url?: string) => {
      return dispatch(fetchNetFlowData({ clientUrl: url || clientUrl }));
    },
    [dispatch, clientUrl],
  );

  return {
    configure: configureInternal,
    isConfiguring,
    configError,
    configMessage,
    clearMessage,
    resetConfig,
    refreshData,
  };
};
