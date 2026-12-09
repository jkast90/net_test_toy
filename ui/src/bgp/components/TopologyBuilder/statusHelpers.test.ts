import { describe, expect, it } from "vitest";
import { getGRETunnelStatus, getNodeStatus, type StatusConfig } from "./statusHelpers";

const config: StatusConfig = {
  daemons: [
    { name: "d1", status: "running", networks: [{ name: "lab" }] },
    { name: "d2", status: "exited" },
  ],
  hosts: [{ name: "h1", status: "running", networks: ["lab-str"] }],
};

describe("getNodeStatus", () => {
  it("reports running, down and saved containers", () => {
    expect(getNodeStatus("d1", "daemon", config)).toBe("running");
    expect(getNodeStatus("d2", "daemon", config)).toBe("down");
    expect(getNodeStatus("missing", "daemon", config)).toBe("saved");
    expect(getNodeStatus("h1", "host", config)).toBe("running");
  });

  it("marks a network deployed when a running container is attached", () => {
    expect(getNodeStatus("lab", "network", config)).toBe("running");
    expect(getNodeStatus("other", "network", config)).toBe("saved");
  });
});

describe("getGRETunnelStatus", () => {
  it("is saved without link data or config", () => {
    expect(getGRETunnelStatus(undefined, config)).toBe("saved");
    expect(getGRETunnelStatus({ container_name: "d1" }, null)).toBe("saved");
  });

  it("combines both sides of the tunnel", () => {
    expect(getGRETunnelStatus({ container_name: "d1", reciprocalContainerName: "h1" }, config)).toBe("established");
    expect(getGRETunnelStatus({ container_name: "d1", reciprocalContainerName: "d2" }, config)).toBe("idle");
    expect(getGRETunnelStatus({ container_name: "d2", reciprocalContainerName: "missing" }, config)).toBe("down");
    expect(getGRETunnelStatus({ container_name: "d1" }, config)).toBe("running");
  });
});
