import { expect, test } from "./fixtures/test";

import { labFixtures } from "./fixtures/lab";

// Runs against `yarn dev` alone: no lab, no API. It checks that the shell renders and the routes are wired.
test.describe("App shell", () => {
  let unhandled: Set<string>;
  test.beforeEach(async ({ page }) => {
    unhandled = await labFixtures(page);
  });
  test.afterEach(() => {
    expect([...unhandled], "all API calls use deliberate fixtures").toEqual([]);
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
    await page.getByRole("link", { name: "NetFlow", exact: true }).click();
    await expect(page).toHaveURL(/\/netflow$/);
    await expect(page.getByText("NetFlow Statistics", { exact: true }).first()).toBeVisible();
    await page.getByRole("link", { name: "About" }).click();
    await expect(page).toHaveURL(/\/about$/);
    await expect(page.getByRole("heading", { level: 1, name: /Welcome to RouteHerald/ })).toBeVisible();
  });

  test("shows the not-found page for an unknown route", async ({ page }) => {
    await page.goto("/no-such-page");
    await expect(page.getByRole("heading", { name: /404/ })).toBeVisible();
  });
});
