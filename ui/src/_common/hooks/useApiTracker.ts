import { useSyncExternalStore } from "react";
import { apiTracker } from "../utils/apiTracker";

const subscribe = (onChange: () => void) => apiTracker.subscribe(() => onChange());
const getSnapshot = () => apiTracker.getActiveCount();

export function useApiTracker() {
  const activeRequests = useSyncExternalStore(subscribe, getSnapshot);
  const isLoading = activeRequests > 0;

  return {
    activeRequests,
    isLoading,
    hasActiveRequests: isLoading,
  };
}
