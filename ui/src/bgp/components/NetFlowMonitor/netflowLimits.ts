/**
 * Persisted NetFlow pane limits: storage keys, defaults and the hooks other
 * components use to read the stored limits.
 */

import { useState, useEffect } from "react";

export const TALKERS_LIMIT_STORAGE_KEY = "netflow-top-talkers-limit";
export const CONVERSATIONS_LIMIT_STORAGE_KEY = "netflow-top-conversations-limit";
export const FLOWS_LIMIT_STORAGE_KEY = "netflow-recent-flows-limit";
export const DEFAULT_LIMIT = 10;
export const DEFAULT_FLOWS_LIMIT = 100;

function useStoredLimit(storageKey: string, defaultLimit: number): number {
  const [limit, setLimit] = useState<number>(() => {
    const stored = localStorage.getItem(storageKey);
    return stored ? parseInt(stored, 10) : defaultLimit;
  });

  useEffect(() => {
    const handleStorageChange = () => {
      const stored = localStorage.getItem(storageKey);
      if (stored) {
        setLimit(parseInt(stored, 10));
      }
    };

    window.addEventListener("storage", handleStorageChange);
    return () => window.removeEventListener("storage", handleStorageChange);
  }, [storageKey]);

  return limit;
}

export const useTopTalkersLimit = () => useStoredLimit(TALKERS_LIMIT_STORAGE_KEY, DEFAULT_LIMIT);
export const useTopConversationsLimit = () => useStoredLimit(CONVERSATIONS_LIMIT_STORAGE_KEY, DEFAULT_LIMIT);
export const useRecentFlowsLimit = () => useStoredLimit(FLOWS_LIMIT_STORAGE_KEY, DEFAULT_FLOWS_LIMIT);
