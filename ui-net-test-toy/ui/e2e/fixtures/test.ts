import { expect, test as base } from "@playwright/test";

// Every offline UI test must be quiet; fixture failures should not hide behind a rendered shell.
export const test = base.extend<{ browserConsole: void; expectedConsoleErrors: string[] }>({
  expectedConsoleErrors: [[], { option: true }],
  browserConsole: [
    async ({ page, expectedConsoleErrors }, use) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => {
        if (["error", "warning"].includes(message.type())) errors.push(message.text());
      });
      await use();
      expect(errors, "browser console").toEqual(expectedConsoleErrors);
    },
    { auto: true },
  ],
});

export { expect };
