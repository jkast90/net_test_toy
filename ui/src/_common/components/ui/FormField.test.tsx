import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { InputField, SelectField } from "./FormField";

describe("FormField", () => {
  it("InputField forwards native props and marks required", async () => {
    const onChange = vi.fn();
    render(<InputField label="Path" required value="" onChange={onChange} placeholder="/index.html" />);
    expect(screen.getByText("*")).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText("/index.html"), "a");
    expect(onChange).toHaveBeenCalledOnce();
  });

  it("SelectField lists its options and reports a change", async () => {
    const onChange = vi.fn();
    render(
      <SelectField
        label="Method"
        value="GET"
        onChange={onChange}
        options={[
          { value: "GET", label: "GET" },
          { value: "POST", label: "POST" },
        ]}
      />,
    );
    await userEvent.selectOptions(screen.getByRole("combobox"), "POST");
    expect(onChange).toHaveBeenCalledOnce();
  });
});
