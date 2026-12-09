import { render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import type { ReactElement } from "react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import CreateDaemonDialog from "./CreateDaemonDialog";
import { store } from "../../../_common/store/store";
import type { DaemonForm } from "../../hooks/useTopologyForms";

const renderWithStore = (ui: ReactElement) => render(<Provider store={store}>{ui}</Provider>);

const daemon: DaemonForm = {
  daemon_type: "gobgp",
  name: "",
  asn: "",
  router_id: "",
  ip_address: "",
  network: "net",
  color: "#4CAF50",
};

describe("CreateDaemonDialog", () => {
  it("reports edits as (field, value) pairs", async () => {
    const onChange = vi.fn();
    renderWithStore(
      <CreateDaemonDialog open daemonData={daemon} onClose={vi.fn()} onSave={vi.fn()} onChange={onChange} />,
    );

    await userEvent.type(screen.getByPlaceholderText("my-gobgp-1"), "a");
    expect(onChange).toHaveBeenCalledWith("name", "a");

    await userEvent.selectOptions(screen.getAllByRole("combobox")[0], "frr");
    expect(onChange).toHaveBeenCalledWith("daemon_type", "frr");
  });

  it("copies the router id into the ip address", async () => {
    const onChange = vi.fn();
    renderWithStore(
      <CreateDaemonDialog open daemonData={daemon} onClose={vi.fn()} onSave={vi.fn()} onChange={onChange} />,
    );

    await userEvent.type(screen.getByPlaceholderText("192.168.70.1"), "1");
    expect(onChange).toHaveBeenCalledWith("router_id", "1");
    expect(onChange).toHaveBeenCalledWith("ip_address", "1");
  });

  it("locks the name while editing", () => {
    renderWithStore(
      <CreateDaemonDialog open isEditing daemonData={daemon} onClose={vi.fn()} onSave={vi.fn()} onChange={vi.fn()} />,
    );
    expect(screen.getByPlaceholderText("my-gobgp-1")).toBeDisabled();
    expect(screen.getByText("Edit BGP Daemon")).toBeInTheDocument();
  });
});
