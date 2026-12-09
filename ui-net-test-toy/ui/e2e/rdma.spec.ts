import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures/test";
import path from "node:path";
import type { BenchResult, Fabric } from "../src/rdma/types";

// Documentation fixtures, never a substitute for rdma-lab-smoke on Linux.
const fabric: Fabric = {
  bridge: "rdma-br0",
  bridgeUp: true,
  subnet: "10.55.0.0/24",
  health: "up",
  collectedAt: "2026-12-08T12:00:00Z",
  warnings: [],
  modules: ["rdma_rxe", "rdma_ucm", "ib_core", "ib_uverbs"].map((name) => ({
    name,
    loaded: true,
    required: true,
    size: 65536,
    usedBy: 4,
  })),
  sysctls: [
    { key: "net.ipv4.conf.all.accept_local", value: "1", expected: "1", ok: true },
    { key: "net.ipv4.conf.all.rp_filter", value: "0", expected: "0", ok: true },
  ],
  endpoints: [..."abcd"].map((letter, i) => ({
    name: `rdma-${letter}`,
    ip: `10.55.0.${i + 1}`,
    veth: `rxe-veth-${letter}`,
    rxeDev: `rxe_${letter}`,
    linkState: "ACTIVE",
    physicalState: "LINK_UP",
    portState: "PORT_ACTIVE",
    activeMtu: 1024,
    netdevUp: true,
    mtu: 1500,
    containerRunning: true,
    containerStatus: "Up",
    health: "up",
  })),
};

async function shellFixtures(page: Page) {
  await page.addInitScript(() => {
    if (!localStorage.getItem("theme")) localStorage.setItem("theme", "routeherald-dark");
    localStorage.setItem("hasSeenInstructions", "true");
    localStorage.setItem(
      "netstream_container_managers",
      JSON.stringify([{ id: "docs", name: "Documentation lab", url: "http://localhost:5010" }]),
    );
    localStorage.setItem("netstream_selected_container_manager", "docs");
  });
  await page.routeWebSocket("ws://localhost:5010/**", () => {});
  await page.route(/http:\/\/(localhost|127\.0\.0\.1):5010\//, async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    const response =
      pathname === "/config"
        ? {
            container_manager: { url: "http://localhost:5010" },
            monitoring: { url: "http://localhost:5002", bmp_tcp_port: 11019, netflow_udp_port: 2055 },
            daemons: [],
            hosts: [],
          }
        : pathname === "/daemons"
          ? []
          : pathname === "/hosts"
            ? []
            : pathname === "/networks"
              ? []
              : pathname === "/topologies"
                ? { topologies: [] }
                : { status: "ok", name: "Documentation fixture", backend: "docker" };
    await route.fulfill({ json: response });
  });
}

async function screenshot(page: Page, filename: string) {
  // Assert the surrounding chrome before every capture, including the first dark view.
  const headerColor = filename.includes("-light") ? "rgb(255, 255, 255)" : "rgb(20, 26, 33)";
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCSS("background-color", headerColor);
  await expect(page.locator("footer")).toHaveCSS("background-color", headerColor);
  if (process.env.RDMA_SCREENSHOTS !== "1") return;
  await page.evaluate(() => {
    document.getElementById("documentation-fixture-label")?.remove();
    const label = document.createElement("div");
    label.id = "documentation-fixture-label";
    label.textContent = "DOCUMENTATION PREVIEW · FIXTURE DATA · NOT A LIVE BENCHMARK";
    label.style.cssText =
      "background:#12323f;color:#a8e9f4;padding:9px 20px;font:600 11px system-ui;letter-spacing:1.2px;";
    document.querySelector(".rdma-workspace")?.prepend(label);
  });
  await page.screenshot({ path: path.resolve("../../docs/images", filename), fullPage: true, animations: "disabled" });
}

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1280 });
  await shellFixtures(page);
});

test("RDMA navigation, fabric and streamed benchmark results", async ({ page }) => {
  await page.route("**/api/rdma/fabric", (route) => route.fulfill({ json: fabric }));
  let runs = 0;
  await page.route("**/api/rdma/bench", async (route) => {
    const req = route.request().postDataJSON();
    expect(req.server).toBe("rdma-a");
    expect(req.client).toBe("rdma-b");
    runs++;
    const result: BenchResult = {
      mode: req.mode,
      server: req.server,
      client: req.client,
      tool: "ib_send_bw",
      msgBytes: 65536,
      iterations: 32000,
      bwAvgGbps: runs === 1 ? 3.42 : 3.58,
      bwPeakGbps: 3.81,
      msgRateMpps: 0.0065,
      raw: "Example perftest output (documentation fixture)",
      durationMs: 5000,
      startedAt: `2026-12-08T12:00:0${runs}Z`,
    };
    await route.fulfill({
      contentType: "text/event-stream",
      body: `event: line\ndata: {"line":"Example perftest output (documentation fixture)"}\n\nevent: result\ndata: ${JSON.stringify(result)}\n\n`,
    });
  });
  await page.goto("/rdma");
  await expect(page.getByRole("link", { name: "RDMA", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Fabric", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".rdma-workspace").getByText("rdma-br0", { exact: true }).first()).toBeVisible();
  await screenshot(page, "rdma-fabric-dark.png");
  await page.getByRole("tab", { name: "Benchmarks" }).click();
  await page.getByRole("button", { name: "Run benchmark", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Result · ib_send_bw" })).toBeVisible();
  await page.getByRole("button", { name: "Run benchmark", exact: true }).click();
  await expect(page.getByRole("img", { name: "Bandwidth across the last 2 runs, in Gb/s" })).toBeVisible();
  await page.getByRole("tab", { name: "Impairment", exact: true }).click();
  await page.getByRole("tab", { name: "Benchmarks" }).click();
  await expect(page.getByRole("img", { name: "Bandwidth across the last 2 runs, in Gb/s" })).toBeVisible();
  await screenshot(page, "rdma-benchmarks-dark.png");
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await expect(page.locator(".rdma-workspace")).toHaveCSS("background-color", "rgb(242, 245, 248)");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCSS(
    "background-color",
    "rgb(255, 255, 255)",
  );
  await expect(page.locator("footer")).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await screenshot(page, "rdma-benchmarks-light.png");
  await page.getByRole("tab", { name: "Fabric", exact: true }).click();
  await screenshot(page, "rdma-fabric-light.png");
  // Both theme controls update the same preference, including after a reload.
  await page.reload();
  await expect(page.locator(".rdma-workspace")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Change color theme", exact: true }).click();
  await expect(page.locator(".rdma-workspace")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCSS(
    "background-color",
    "rgb(20, 26, 33)",
  );
  await page.getByRole("link", { name: "About", exact: true }).click();
  await expect(page.locator(".rdma-workspace")).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCSS(
    "background-color",
    "rgb(10, 30, 60)",
  );
});

test.describe("agent unavailable", () => {
  // Chromium reports this deliberately mocked HTTP failure. Assert that exact error;
  // application errors, warnings, or extra failed requests must still fail the test.
  test.use({
    expectedConsoleErrors: ["Failed to load resource: the server responded with a status of 503 (Service Unavailable)"],
  });
  test("reports an unavailable RDMA agent", async ({ page }) => {
    await page.route("**/api/rdma/fabric", (route) =>
      route.fulfill({ status: 503, json: { error: "SoftRoCE host is offline" } }),
    );
    await page.goto("/rdma");
    await expect(page.getByText(/Cannot reach the lab agent: SoftRoCE host is offline/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Run benchmark", exact: true })).toHaveCount(0);
  });
});
