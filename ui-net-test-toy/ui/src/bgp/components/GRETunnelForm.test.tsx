import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import GRETunnelForm from "./GRETunnelForm";

const nodes = [
  { name: "a", type: "daemon" as const, networks: [{ name: "lab", ips: ["10.0.0.1"] }] },
  { name: "b", type: "host" as const, networks: [{ name: "lab", ips: ["10.0.0.2"] }] },
];

describe("GRETunnelForm", () => {
  it("pre-selects the initial nodes and interfaces", () => {
    render(
      <GRETunnelForm
        availableNodes={nodes}
        initialSource={{ name: "a", type: "daemon", interfaces: [{ network: "lab", ipv4: "10.0.0.1", gateway: "" }] }}
        initialTarget={{ name: "b", type: "host" }}
      />,
    );
    expect(screen.getByLabelText("Node A *")).toHaveValue("a");
    expect(screen.getByLabelText("Node A *")).toBeDisabled();
    expect(screen.getByLabelText("Node B *")).toHaveValue("b");
  });

  it("generates a tunnel IP pair on the same random octet, and regenerates on request", async () => {
    render(<GRETunnelForm availableNodes={nodes} />);
    const inputs = screen.getAllByPlaceholderText(/10\.255/);
    const octet = (value: string) => value.split(".")[2];
    const [ipA, ipB] = inputs as HTMLInputElement[];
    expect(ipA.value).toMatch(/^10\.255\.\d+\.1$/);
    expect(octet(ipA.value)).toBe(octet(ipB.value));

    await userEvent.click(screen.getByTitle("Generate new random tunnel IPs"));
    expect(ipA.value).toMatch(/^10\.255\.\d+\.1$/);
    expect(octet(ipA.value)).toBe(octet(ipB.value));
  });
});
