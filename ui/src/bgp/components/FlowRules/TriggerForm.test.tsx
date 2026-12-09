import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import TriggerForm from "./TriggerForm";

describe("TriggerForm", () => {
  it("starts from the initial data and reports edits", async () => {
    const onChange = vi.fn();
    render(
      <TriggerForm
        initialData={{ name: "High", enabled: true, conditions: { min_kbps: 5 } }}
        onChange={onChange}
        onSubmit={vi.fn()}
        onCancel={vi.fn()}
        isEditing
      />,
    );
    expect(screen.getByLabelText("Trigger Name *")).toHaveValue("High");
    expect(screen.getByLabelText("Min Kbps")).toHaveValue(5);

    await userEvent.type(screen.getByLabelText("Trigger Name *"), "er");
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ name: "Higher" }));
  });

  it("keeps what is typed when the parent echoes the values back", async () => {
    const { rerender } = render(
      <TriggerForm initialData={{ name: "" }} onChange={vi.fn()} onSubmit={vi.fn()} onCancel={vi.fn()} />,
    );
    const input = screen.getByLabelText("Min Kbps");
    await userEvent.type(input, "1.");
    rerender(
      <TriggerForm
        initialData={{ name: "", conditions: { min_kbps: 1 } }}
        onChange={vi.fn()}
        onSubmit={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    expect(input).toHaveValue(1);
  });
});
