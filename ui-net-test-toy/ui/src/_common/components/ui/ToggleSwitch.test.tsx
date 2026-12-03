import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ToggleSwitch from "./ToggleSwitch";

describe("ToggleSwitch", () => {
  it("shows both labels and its state, and reports a click", async () => {
    const onChange = vi.fn();
    render(<ToggleSwitch id="mode" labelLeft="Off" labelRight="On" checked={false} onChange={onChange} />);
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(screen.getByText("On")).toBeInTheDocument();
    const box = screen.getByRole("checkbox");
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    expect(onChange).toHaveBeenCalledOnce();
  });
});
