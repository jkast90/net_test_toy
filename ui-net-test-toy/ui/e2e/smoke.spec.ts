import { expect, test } from "@playwright/test";

// Runs against `yarn dev` alone: no lab, no API. It checks that the shell renders and the routes are wired.
test.describe("App shell", () => {
  test.beforeEach(async ({ page }) => {
    // Skip the first-visit instructions dialog
    await page.addInitScript(() => localStorage.setItem("hasSeenInstructions", "true"));
  });

  test("renders the navigation", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveTitle(/Route Herald/);
    for (const name of ["Dashboard", "BMP", "NetFlow", "Testing", "RDMA", "Topology"]) {
      await expect(page.getByRole("link", { name, exact: true })).toBeVisible();
    }
  });

  test("navigates between pages", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "BMP", exact: true }).click();
    await expect(page).toHaveURL(/\/bmp$/);
    await page.getByRole("link", { name: "About" }).click();
    await expect(page).toHaveURL(/\/about$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("RouteHerald");
  });

  test("shows the not-found page for an unknown route", async ({ page }) => {
    await page.goto("/no-such-page");
    await expect(page.getByRole("heading", { name: /404/ })).toBeVisible();
  });
});
