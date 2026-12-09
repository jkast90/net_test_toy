// copied from kast-config v0.12.1: vitest/index.js
// update with scripts/sync-kast-config.sh
// The `test:` block the apps' vite configs repeated: jsdom, one context per
// worker, Playwright's e2e/ left alone, and kast-common inlined.

/** What no app's unit tests collect: dependencies, builds (the deployable and the e2e one) and Playwright's specs. */
export const VITEST_EXCLUDE = ["**/node_modules/**", "**/dist/**", "**/.e2e-dist/**", "e2e/**"];

/**
 * The `test` config of an app's vite config: `test: { ...vitestDefaults({ setupFiles: ["src/test/setup.ts"] }) }`.
 *
 * - `environment` `jsdom`. `pool` `vmThreads`: one jsdom per worker, files still isolated.
 * - `exclude` is `VITEST_EXCLUDE` plus yours. `include` is left to vitest's unless given.
 * - `globals` false: tests import `describe`, `it` and `expect`. An app whose
 *   @testing-library/react must unmount between tests (it hooks the global
 *   `afterEach`) passes `true`.
 * - `server.deps.inline` holds `@jkast90/kast-common`, plus yours. Loaded as an external
 *   module, kast-common's test helpers import react-query by its real path, a second
 *   module instance under vmThreads next to the app's, and `useQueryClient()` finds no client.
 */
export function vitestDefaults({
  setupFiles = [],
  environment = "jsdom",
  exclude = [],
  include,
  globals = false,
  inline = [],
} = {}) {
  return {
    environment,
    pool: "vmThreads",
    globals,
    ...(setupFiles.length ? { setupFiles } : {}),
    ...(include ? { include } : {}),
    exclude: [...VITEST_EXCLUDE, ...exclude],
    server: { deps: { inline: ["@jkast90/kast-common", ...inline] } },
  };
}
