/**
 * Custom Hooks
 *
 * Collection of reusable React hooks for common patterns
 */

// Async operations
export { useAsyncMutation, type UseAsyncMutationOptions, type UseAsyncMutationResult } from "./useAsyncMutation";

// Dialog management
export { useDialogManager, type DialogConfig, type DialogState, type UseDialogManagerResult } from "./useDialogManager";

// Operation feedback
export {
  useOperationWithFeedback,
  type OperationFeedback,
  type UseOperationWithFeedbackResult,
} from "./useOperationWithFeedback";

// Toast notifications
export { useToast, type ShowToastOptions } from "./useToast";

// Feedback toast (combines useToast with automatic feedback display)
export {
  useFeedbackToast,
  type Feedback,
  type UseFeedbackToastOptions,
  type FeedbackToastState,
} from "./useFeedbackToast";

// Dashboard layout state management
export { useDashboardLayout, type UseDashboardLayoutOptions, type DashboardLayoutState } from "./useDashboardLayout";

// Clipboard operations
export { useClipboard, type UseClipboardOptions, type UseClipboardReturn } from "./useClipboard";

// Existing hooks (re-exported for convenience)
export { useAppDispatch, useAppSelector } from "../store/hooks";
export { useFlowSpec } from "./useFlowSpec";
export { useFlowSpecOperationsWithFeedback } from "./useFlowSpecOperationsWithFeedback";
export { useLabManager, useLabManagerOperations } from "./useLabManager";
export { useLabManagerOperationsWithFeedback } from "./useLabManagerOperationsWithFeedback";
export { useNetworkTesting } from "./useNetworkTesting";
export { useNetworkTestingParams } from "./useNetworkTestingParams";
export { useTopologyManager } from "./useTopologyManager";
export { useDockerNetworks } from "./useDockerNetworks";

// NetFlow hooks
export { useNetFlowConfig } from "./useNetFlow";

// Neighbor hooks
export { useNeighbors, useNeighborOperations } from "./useNeighbors";

// Route hooks
export { useRoutes } from "./useRoutes";
export { useRouteOperations } from "./useRouteOperations";

// Trigger hooks
export { useTriggerEvaluation } from "./useTriggerEvaluation";
