import { expect, test } from "@playwright/test";
import path from "node:path";
import { galleryFixtures } from "./fixtures/gallery";

// Representative fixture data only. This does not create containers or run network traffic.
for (const [route, name, ready] of [
  ["/topology", "bgp-topology", "demo-fabric"],
  ["/dashboard", "bgp-dashboard", "System Overview"],
  ["/bmp", "bmp-monitor", "BMP Routes"],
  ["/netflow", "netflow-monitor", "NetFlow Statistics"],
  ["/testing", "network-testing", "Network Testing"],
]) {
  test(`documentation gallery: ${name}`, async ({ page }) => {
    await page.setViewportSize({
      width: 1800,
      height: name === "bgp-topology" || name === "network-testing" ? 900 : 1100,
    });
    await page.clock.setFixedTime(new Date("2026-12-08T12:00:10Z"));
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (["error", "warning"].includes(m.type())) errors.push(m.text());
    });
    const unhandled = await galleryFixtures(page);
    await page.goto(`http://localhost:3100${route}`);
    await expect(page.getByText(ready, { exact: false }).first()).toBeVisible();
    if (name === "bgp-topology") {
      await expect(page.getByText("core (gobgp)", { exact: true }).last()).toBeVisible();
      const items = page.getByText("Map Items (", { exact: false });
      if (await items.isVisible()) await items.click();
    }
    if (name === "bgp-dashboard") {
      await page.getByRole("button", { name: "Refresh", exact: true }).click();
      await expect(page.getByText("Established", { exact: true }).first()).toBeVisible();
    }
    if (name === "network-testing") {
      await page.locator('input[type="number"]').first().fill("3");
      await page.locator("select").nth(0).selectOption("10.70.0.21");
      await page.locator("select").nth(1).selectOption("10.70.0.22");
      await page.getByRole("button", { name: "Run Test", exact: true }).last().click();
      await expect(page.getByText(/3 packets transmitted/)).toBeVisible();
    }
    if (name === "netflow-monitor") {
      await expect(page.getByText("10.70.0.21", { exact: true }).first()).toBeVisible();
      await expect(page.getByText("TCP", { exact: true }).first()).toBeVisible();
    }
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all(
        document
          .getAnimations()
          .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
          .map((a) => a.finished.catch(() => {})),
      );
      const label = document.createElement("div");
      label.textContent = "DOCUMENTATION PREVIEW · SAMPLE TOPOLOGY AND TELEMETRY · NOT A LIVE LAB";
      label.style.cssText =
        "position:fixed;top:76px;right:24px;z-index:10001;border-radius:4px;background:#12323f;color:#a8e9f4;padding:7px 20px;font:600 11px system-ui;letter-spacing:1.2px";
      document.body.append(label);
    });
    if (process.env.DOC_SCREENSHOTS === "1")
      await page.screenshot({
        path: path.resolve("../../docs/images", `${name}.png`),
        fullPage: false,
        animations: "disabled",
      });
    expect([...unhandled], "all API calls use deliberate fixtures").toEqual([]);
    expect(errors, "browser console").toEqual([]);
  });
}
