import { describe, it, expect, vi } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useAsyncMutation } from "./useAsyncMutation";

describe("useAsyncMutation", () => {
  it("runs the latest mutation function and reports success", async () => {
    const onSuccess = vi.fn();
    const { result } = renderHook(() => useAsyncMutation(async (n: number) => n * 2, { onSuccess }));
    let value: number | null = null;
    await act(async () => {
      value = await result.current.mutate(4);
    });
    expect(value).toBe(8);
    expect(result.current.data).toBe(8);
    expect(result.current.isSuccess).toBe(true);
    expect(onSuccess).toHaveBeenCalledWith(8, 4);
  });

  it("captures errors and calls onError", async () => {
    const onError = vi.fn();
    const { result } = renderHook(() =>
      useAsyncMutation(
        async (_n: number): Promise<number> => {
          throw new Error("nope");
        },
        { onError },
      ),
    );
    await act(async () => {
      await result.current.mutate(1);
    });
    expect(result.current.isError).toBe(true);
    expect(result.current.error?.message).toBe("nope");
    expect(onError).toHaveBeenCalled();
  });
});
