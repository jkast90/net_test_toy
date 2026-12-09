import type { Page } from "@playwright/test";
import type { TopologyDetails } from "../../src/_common/services/topology/types";
import type { BMPPeer, BMPRoute } from "../../src/_common/services/bmp/types";
import type { NetFlowRecord, NetFlowStats } from "../../src/_common/services/netflow/types";

const time = "2026-12-08T12:00:00Z";
const manager = "http://localhost:5010";
const topology = {
  name: "demo-fabric",
  description: "Documentation fixture: three routers and two test hosts",
  active: 1,
  created_at: time,
  updated_at: time,
};
const daemons = ["edge-a", "core", "edge-b"].map((name, i) => ({
  name,
  id: name,
  type: i === 1 ? ("gobgp" as const) : ("frr" as const),
  daemon_type: i === 1 ? "gobgp" : "frr",
  status: "running",
  asn: 65101 + i,
  router_id: `10.70.0.${11 + i}`,
  ip_address: `10.70.0.${11 + i}`,
  api_port: 6001 + i,
  networks: [{ name: "fabric-lan", ips: [`10.70.0.${11 + i}`] }],
  interfaces: [{ network: "fabric-lan", ipv4: `10.70.0.${11 + i}`, gateway: "10.70.0.1", mac: "" }],
  color: i === 1 ? "#166534" : "#1565c0",
  map_x: 400 + i * 480,
  map_y: i === 1 ? 190 : 320,
  created: time,
}));
const hosts = ["client-a", "client-b"].map((name, i) => ({
  name,
  id: name,
  status: "running",
  gateway_daemon: daemons[i * 2].name,
  gateway_ip: daemons[i * 2].ip_address,
  container_ip: `10.70.0.${21 + i}`,
  loopback_ip: `192.0.2.${11 + i}`,
  loopback_network: `192.0.2.${11 + i}/32`,
  networks: [{ name: "fabric-lan", ips: [`10.70.0.${21 + i}`] }],
  interfaces: [{ network: "fabric-lan", ipv4: `10.70.0.${21 + i}`, gateway: daemons[i * 2].ip_address, mac: "" }],
  color: "#5d4037",
  map_x: 400 + i * 960,
  map_y: 480,
  created: time,
}));
const network = {
  id: "fabric-lan",
  name: "fabric-lan",
  subnet: "10.70.0.0/24",
  gateway: "10.70.0.1",
  driver: "bridge",
  map_x: 880,
  map_y: 70,
  containers: [...daemons, ...hosts].map((n) => ({ id: n.name, name: n.name, ipv4: n.interfaces[0].ipv4 })),
};
const details: TopologyDetails = {
  topology,
  networks: [network],
  nodes: [],
  daemons: daemons.map((d) => ({ ...d, networks: ["fabric-lan"] })),
  hosts,
  bgp_sessions: [0, 2].map((i) => ({
    id: i + 1,
    topology_name: topology.name,
    daemon1: daemons[1].name,
    daemon1_ip: daemons[1].ip_address,
    daemon1_asn: daemons[1].asn,
    daemon2: daemons[i].name,
    daemon2_ip: daemons[i].ip_address,
    daemon2_asn: daemons[i].asn,
    network: "fabric-lan",
    status: "established",
    arc: i === 0 ? -70 : 70,
  })),
  gre_links: [],
  external_nodes: [],
  connections: [...daemons, ...hosts].map((n) => ({
    id: n.name,
    network: "fabric-lan",
    container: n.name,
    container_type: n.name.startsWith("client") ? "host" : "daemon",
    ip_address: n.interfaces[0].ipv4,
  })),
  bgp_peers: [],
  bgp_routes: [],
  gre_tunnels: [],
  taps: [],
  triggers: [],
};
const peers: BMPPeer[] = daemons.map((d) => ({
  id: d.name,
  address: d.ip_address,
  as: d.asn,
  router_id: d.router_id,
  state: "up",
  uptime: 86400,
  timestamp: time,
  daemon_type: d.type,
}));
const routes: BMPRoute[] = ["192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24"].map((prefix, i) => ({
  prefix,
  next_hop: daemons[i].ip_address,
  as_path: [daemons[i].asn],
  local_pref: 100,
  med: 0,
  timestamp: time,
  route_type: "advertised",
}));
const flows: NetFlowRecord[] = Array.from({ length: 8 }, (_, i) => ({
  id: `flow-${i}`,
  timestamp: time,
  source_ip: i % 2 ? "10.70.0.22" : "10.70.0.21",
  destination_ip: ["198.51.100.10", "203.0.113.20", "192.0.2.53"][i % 3],
  source_port: 42000 + i,
  destination_port: [443, 5201, 53][i % 3],
  protocol: i % 3 === 2 ? 17 : 6,
  protocol_name: i % 3 === 2 ? "UDP" : "TCP",
  bytes: (8 - i) * 1200000,
  packets: (8 - i) * 1000,
  start_time: time,
  end_time: time,
  duration_ms: 5000,
}));
const stats: NetFlowStats = {
  total_flows: 8,
  active_flows: 8,
  total_bytes: flows.reduce((n, f) => n + f.bytes, 0),
  total_packets: 36000,
  flows_per_second: 12,
  bytes_per_second: 8640000,
  packets_per_second: 7200,
  top_talkers: [],
  top_protocols: [6, 17].map((protocol) => {
    const matching = flows.filter((flow) => flow.protocol === protocol);
    return {
      protocol,
      protocol_name: protocol === 6 ? "TCP" : "UDP",
      bytes: matching.reduce((sum, flow) => sum + flow.bytes, 0),
      packets: matching.reduce((sum, flow) => sum + flow.packets, 0),
      flow_count: matching.length,
      percentage: (matching.length / flows.length) * 100,
    };
  }),
  last_update: time,
};

export async function galleryFixtures(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem("hasSeenInstructions", "true");
    localStorage.setItem("theme", "routeherald-dark");
    localStorage.setItem(
      "netstream_container_managers",
      JSON.stringify([{ id: "docs", name: "Documentation lab", url: "http://localhost:5010" }]),
    );
    localStorage.setItem("netstream_selected_container_manager", "docs");
    for (const [key, panes] of Object.entries({
      customDashboardPanes: ["system-overview", "bgp-neighbors-summary", "active-routes"],
      "bmp-monitor-layout": ["bmp-routes", "bmp-stats"],
      "netflow-monitor-layout": ["netflow-statistics", "protocol-distribution", "top-talkers"],
    })) {
      localStorage.setItem(key, JSON.stringify(panes));
      localStorage.setItem(`${key}-columns`, key === "bmp-monitor-layout" ? "2" : "3");
    }
  });
  await page.routeWebSocket("ws://localhost:5010/**", (ws) => {
    if (ws.url().includes("/tools/ws/start"))
      ws.onMessage(() => {
        const output = [
          "PING 10.70.0.22 (10.70.0.22): 56 data bytes",
          "64 bytes from 10.70.0.22: icmp_seq=1 ttl=64 time=0.34 ms",
          "64 bytes from 10.70.0.22: icmp_seq=2 ttl=64 time=0.31 ms",
          "64 bytes from 10.70.0.22: icmp_seq=3 ttl=64 time=0.36 ms",
          "--- 10.70.0.22 ping statistics ---",
          "3 packets transmitted, 3 received, 0% packet loss",
          "rtt min/avg/max = 0.31/0.34/0.36 ms",
        ];
        for (const line of output) ws.send(JSON.stringify({ output: line }));
        ws.send(JSON.stringify({ status: "finished" }));
      });
    else if (ws.url().includes("/tools/ws/active")) ws.send(JSON.stringify({ tests: [] }));
  });
  const unhandled = new Set<string>();
  await page.route(/http:\/\/(localhost|127\.0\.0\.1):5010\//, async (route) => {
    const p = new URL(route.request().url()).pathname;
    let json: unknown;
    if (p === "/") json = { message: "NetStream Container Management API", status: "ok", backend: "containerlab" };
    else if (p === "/config")
      json = {
        container_manager: { url: manager },
        monitoring: { url: "http://localhost:5002", bmp_tcp_port: 11019, netflow_udp_port: 2055 },
        daemons: daemons.map((d) => ({
          ...d,
          asn: String(d.asn),
          url: `${manager}/proxy/${d.name}`,
          websockets: { bgp_stream: "", neighbors: "", routes: "" },
        })),
        hosts: hosts.map((h) => ({
          ...h,
          url: `${manager}/proxy/${h.name}`,
          websockets: { tools_start: "", tools_active: "", traffic_active: "" },
        })),
      };
    else if (p === "/daemons") json = daemons;
    else if (p === "/hosts") json = hosts;
    else if (p === "/networks") json = [network];
    else if (p === "/topologies") json = { topologies: [topology] };
    else if (p === "/topologies/active") json = { active: topology };
    else if (p.endsWith("/details")) json = details;
    else if (p.endsWith("/networks")) {
      const d = daemons.find((d) => p.includes(d.name));
      json = { networks: [{ name: "fabric-lan", ipv4_address: d?.ip_address ?? "10.70.0.21", gateway: "10.70.0.1" }] };
    } else if (p.endsWith("/tunnels")) json = { tunnels: [] };
    else if (p.endsWith("/bmp/peers")) json = { peers };
    else if (p.endsWith("/bmp/routes"))
      json = {
        routes: Object.fromEntries(
          peers.map((p, i) => [p.address, { advertised: [routes[i]], received: routes.filter((_, j) => j !== i) }]),
        ),
      };
    else if (p.endsWith("/bmp/stats"))
      json = {
        total_peers: 3,
        active_peers: 3,
        total_routes: 9,
        total_prefixes: 3,
        messages_per_second: 24,
        last_update: time,
      };
    else if (p.endsWith("/bmp/flowspec"))
      json = [
        {
          id: "sample-dns-limit",
          match: { destination: "192.0.2.0/24", protocol: 17, destination_port: 53 },
          actions: { action: "rate-limit", rate: 1000000 },
          timestamp: time,
        },
      ];
    else if (p.endsWith("/netflow/stats")) json = stats;
    else if (p.endsWith("/netflow/flows")) json = { flows };
    else if (p.endsWith("/neighbor"))
      json = {
        neighbors: daemons
          .filter((d) => !p.includes(d.name) && (p.includes("core") || d.name === "core"))
          .map((d) => ({
            neighbor_ip: d.ip_address,
            remote_as: d.asn,
            state: "Established",
            uptime: 86400,
            prefixes_received: 3,
          })),
      };
    else if (p.endsWith("/route")) json = { routes };
    else if (p.endsWith("/backends")) json = { backends: ["frr", "gobgp"] };
    else if (p.endsWith("/health")) json = { status: "healthy", uptime: 86400 };
    else if (p.endsWith("/triggers") || p.endsWith("/triggered_events")) json = [];
    else {
      unhandled.add(p);
      json = {};
    }
    await route.fulfill({ json });
  });
  return unhandled;
}
