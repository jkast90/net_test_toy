// copied from kast-config v0.12.1: vitest/index.d.ts
// update with scripts/sync-kast-config.sh
export interface VitestDefaultsOptions {
  /** Run before each test file (`src/test/setup.ts`). Default none. */
  setupFiles?: string[];
  /** Default `jsdom`; `node` for a package with no DOM. */
  environment?: string;
  /** Collected nowhere, beyond `VITEST_EXCLUDE`. */
  exclude?: string[];
  /** Vitest's default pattern unless given. */
  include?: string[];
  /** Default false. True for @testing-library/react's automatic cleanup. */
  globals?: boolean;
  /** Inlined into the test bundle beyond `@jkast90/kast-common` (homepage: `[/\.js$/]` for JSX in .js). */
  inline?: (string | RegExp)[];
}
export interface VitestDefaults {
  environment: string;
  pool: "vmThreads";
  globals: boolean;
  setupFiles?: string[];
  include?: string[];
  exclude: string[];
  server: { deps: { inline: (string | RegExp)[] } };
}
/** `node_modules`, `dist`, `.e2e-dist` and `e2e/`. */
export declare const VITEST_EXCLUDE: string[];
/** The `test` config to spread into an app's vite config. */
export declare function vitestDefaults(options?: VitestDefaultsOptions): VitestDefaults;
