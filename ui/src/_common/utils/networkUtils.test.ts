import { describe, expect, it } from "vitest";
import { applyHpingPreset, buildToolOptions, getAllIPs } from "./networkUtils";

describe("getAllIPs", () => {
  it("collects loopback, container, network and tunnel addresses and skips string networks", () => {
    const ips = getAllIPs({
      loopback_ip: "10.0.0.1",
      container_ip: "172.20.0.2",
      networks: ["legacy", { name: "lan", ips: ["192.168.1.2/24", "192.168.1.9/24"] }],
      tunnels: [{ tunnel_name: "gre0", tunnel_ip: "10.9.0.1/30", remote_ip: "1.1.1.1" }],
    });
    expect(ips.map((i) => i.ip)).toEqual(["10.0.0.1", "172.20.0.2", "192.168.1.9", "10.9.0.1"]);
    expect(ips[3].label).toBe("Tunnel gre0 (10.9.0.1 → 1.1.1.1)");
  });
});

describe("applyHpingPreset", () => {
  it("applies the preset and keeps the other params", () => {
    const next = applyHpingPreset("UDP Flood", { preset: "", protocol: "tcp", count: 5, flood: false });
    expect(next).toMatchObject({ preset: "UDP Flood", protocol: "udp", flood: true, count: 5, verbose: true });
  });
});

describe("buildToolOptions", () => {
  it("maps hping camelCase params to the backend names", () => {
    const hping = {
      protocol: "tcp",
      count: 1,
      flood: false,
      verbose: false,
      frag: false,
      syn: true,
      ttl: 64,
      interval: "u1",
      data: 0,
      randSource: true,
      sourcePort: 1,
      destPort: 2,
      firewallId: 3,
    };
    const curl = {
      path: "/",
      method: "GET",
      resolve: "",
      interface: "",
      count: 1,
      sleep: "",
      caCert: "",
      header: "",
      dataBinary: "",
      verbose: false,
      showHeaders: false,
      veryVerbose: false,
      insecure: false,
    };
    expect(buildToolOptions("hping", {}, {}, {}, hping, curl)).toMatchObject({ rand_source: true, dest_port: 2 });
    expect(buildToolOptions("ping", { count: 3 }, {}, {}, hping, curl)).toEqual({ count: 3 });
    expect(buildToolOptions("nope", {}, {}, {}, hping, curl)).toEqual({});
  });
});
