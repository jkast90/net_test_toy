import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useHoverDelete } from "./useHoverDelete";

describe("useHoverDelete", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("is hidden while idle", () => {
    const { result } = renderHook(() => useHoverDelete({ isHovered: false, isSelected: false }));
    expect(result.current.showDeleteButton).toBe(false);
  });

  it("shows immediately on hover and hides after the delay", () => {
    const { result, rerender } = renderHook((props) => useHoverDelete(props), {
      initialProps: { isHovered: false, isSelected: false, delay: 500 },
    });
    rerender({ isHovered: true, isSelected: false, delay: 500 });
    expect(result.current.showDeleteButton).toBe(true);

    rerender({ isHovered: false, isSelected: false, delay: 500 });
    expect(result.current.showDeleteButton).toBe(true);
    act(() => {
      vi.advanceTimersByTime(499);
    });
    expect(result.current.showDeleteButton).toBe(true);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current.showDeleteButton).toBe(false);
  });

  it("stays visible while the button itself is hovered", () => {
    const { result, rerender } = renderHook((props) => useHoverDelete(props), {
      initialProps: { isHovered: true, isSelected: false },
    });
    rerender({ isHovered: false, isSelected: false });
    act(() => {
      result.current.deleteButtonProps.onMouseEnter();
    });
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(result.current.showDeleteButton).toBe(true);

    act(() => {
      result.current.deleteButtonProps.onMouseLeave();
    });
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(result.current.showDeleteButton).toBe(false);
  });

  it("never shows when disabled", () => {
    const { result } = renderHook(() => useHoverDelete({ isHovered: true, isSelected: true, enabled: false }));
    expect(result.current.showDeleteButton).toBe(false);
  });
});
