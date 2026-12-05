import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { store } from "../../store/store";
import ConfirmDeleteDialog from "./ConfirmDeleteDialog";

const renderWithStore = (ui: ReactElement) => render(<Provider store={store}>{ui}</Provider>);

describe("ConfirmDeleteDialog", () => {
  it("renders nothing while closed", () => {
    renderWithStore(<ConfirmDeleteDialog open={false} onClose={vi.fn()} onConfirm={vi.fn()} itemName="route" />);
    expect(screen.queryByText("Confirm Delete")).not.toBeInTheDocument();
  });

  it("names the item and reports cancel", async () => {
    const onClose = vi.fn();
    renderWithStore(<ConfirmDeleteDialog open onClose={onClose} onConfirm={vi.fn()} itemName="10.0.0.0/24" />);
    expect(screen.getByText("10.0.0.0/24")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("confirms on Delete", async () => {
    const onConfirm = vi.fn();
    renderWithStore(<ConfirmDeleteDialog open onClose={vi.fn()} onConfirm={onConfirm} itemName="x" />);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalled();
  });
});
