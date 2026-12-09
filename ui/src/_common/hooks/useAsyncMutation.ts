import { useState, useCallback, useRef, useEffect } from "react";

/**
 * Options for useAsyncMutation
 */
export interface UseAsyncMutationOptions<TArgs, TResult> {
  /**
   * Callback fired when mutation succeeds
   */
  onSuccess?: (result: TResult, args: TArgs) => void | Promise<void>;

  /**
   * Callback fired when mutation fails
   */
  onError?: (error: Error, args: TArgs) => void;

  /**
   * Callback fired when mutation is settled (success or error)
   */
  onSettled?: (result: TResult | null, error: Error | null, args: TArgs) => void;

  /**
   * Success message to display (if using notification system)
   */
  successMessage?: string | ((result: TResult, args: TArgs) => string);

  /**
   * Error message to display (if using notification system)
   */
  errorMessage?: string | ((error: Error, args: TArgs) => string);

  /**
   * Whether to throw errors instead of catching them
   * @default false
   */
  throwOnError?: boolean;

  /**
   * Whether to reset state after successful mutation
   * @default false
   */
  resetOnSuccess?: boolean;

  /**
   * Debounce delay in milliseconds
   * @default 0
   */
  debounce?: number;
}

/**
 * Result returned by useAsyncMutation
 */
export interface UseAsyncMutationResult<TArgs, TResult> {
  /** Execute the mutation */
  mutate: (args: TArgs) => Promise<TResult | null>;

  /** Execute the mutation asynchronously (doesn't throw) */
  mutateAsync: (args: TArgs) => Promise<TResult | null>;

  /** Whether the mutation is currently loading */
  isLoading: boolean;

  /** Whether the mutation has succeeded */
  isSuccess: boolean;

  /** Whether the mutation has failed */
  isError: boolean;

  /** Error if the mutation failed */
  error: Error | null;

  /** Result data from the last successful mutation */
  data: TResult | null;

  /** Reset the mutation state */
  reset: () => void;

  /** The loading state can be manually set if needed */
  setIsLoading: (loading: boolean) => void;
}

/**
 * Custom hook for handling async mutations with loading and error states
 *
 * Standardizes try-catch-finally patterns for async operations
 *
 * @example
 * ```typescript
 * // Basic usage
 * const createNeighbor = useAsyncMutation(
 *   (data: NeighborData) => api.createNeighbor(data),
 *   {
 *     onSuccess: () => {
 *       notifications.success('Neighbor created!');
 *       refetch();
 *     },
 *     onError: (error) => {
 *       notifications.error(`Failed: ${error.message}`);
 *     }
 *   }
 * );
 *
 * // In component
 * <button
 *   onClick={() => createNeighbor.mutate(formData)}
 *   disabled={createNeighbor.isLoading}
 * >
 *   {createNeighbor.isLoading ? 'Creating...' : 'Create'}
 * </button>
 *
 * {createNeighbor.error && (
 *   <Alert type="error">{createNeighbor.error.message}</Alert>
 * )}
 * ```
 */
export function useAsyncMutation<TArgs = void, TResult = unknown>(
  mutationFn: (args: TArgs) => Promise<TResult>,
  options: UseAsyncMutationOptions<TArgs, TResult> = {},
): UseAsyncMutationResult<TArgs, TResult> {
  const { onSuccess, onError, onSettled, throwOnError = false, resetOnSuccess = false, debounce = 0 } = options;

  const [isLoading, setIsLoading] = useState(false);
  const [isSuccess, setIsSuccess] = useState(false);
  const [isError, setIsError] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [data, setData] = useState<TResult | null>(null);

  // Use refs to avoid recreating the mutation function
  const mutationFnRef = useRef(mutationFn);
  const onSuccessRef = useRef(onSuccess);
  const onErrorRef = useRef(onError);
  const onSettledRef = useRef(onSettled);
  const debounceTimerRef = useRef<NodeJS.Timeout | null>(null);

  // Update refs when callbacks change
  useEffect(() => {
    mutationFnRef.current = mutationFn;
    onSuccessRef.current = onSuccess;
    onErrorRef.current = onError;
    onSettledRef.current = onSettled;
  });

  const reset = useCallback(() => {
    setIsLoading(false);
    setIsSuccess(false);
    setIsError(false);
    setError(null);
    setData(null);
  }, []);

  const executeMutation = useCallback(
    async (args: TArgs): Promise<TResult | null> => {
      setIsLoading(true);
      setIsSuccess(false);
      setIsError(false);
      setError(null);

      try {
        const result = await mutationFnRef.current(args);

        setData(result);
        setIsSuccess(true);

        // Call onSuccess callback
        await onSuccessRef.current?.(result, args);

        // Call onSettled callback
        onSettledRef.current?.(result, null, args);

        // Reset state if configured
        if (resetOnSuccess) {
          setTimeout(reset, 0);
        }

        return result;
      } catch (err) {
        const error = err instanceof Error ? err : new Error("Unknown error occurred");

        setError(error);
        setIsError(true);

        // Call onError callback
        onErrorRef.current?.(error, args);

        // Call onSettled callback
        onSettledRef.current?.(null, error, args);

        // Throw error if configured
        if (throwOnError) {
          throw error;
        }

        return null;
      } finally {
        setIsLoading(false);
      }
    },
    [throwOnError, resetOnSuccess, reset],
  );

  const mutateAsync = useCallback(
    async (args: TArgs): Promise<TResult | null> => {
      if (debounce > 0) {
        // Clear existing debounce timer
        if (debounceTimerRef.current) {
          clearTimeout(debounceTimerRef.current);
        }

        // Create new promise that resolves after debounce
        return new Promise((resolve) => {
          debounceTimerRef.current = setTimeout(async () => {
            const result = await executeMutation(args);
            resolve(result);
          }, debounce);
        });
      }

      return executeMutation(args);
    },
    [debounce, executeMutation],
  );

  // Alias for mutateAsync that throws errors
  const mutate = useCallback(
    async (args: TArgs): Promise<TResult | null> => {
      return mutateAsync(args);
    },
    [mutateAsync],
  );

  return {
    mutate,
    mutateAsync,
    isLoading,
    isSuccess,
    isError,
    error,
    data,
    reset,
    setIsLoading,
  };
}
