// copied from kast-config v0.12.1: eslint/index.d.ts
// update with scripts/sync-kast-config.sh
import type { Linter } from "eslint";
import type { defineConfig } from "eslint/config";

/** Config objects (with `extends`) for defineConfig(). */
export type Preset = Parameters<typeof defineConfig>;

export declare const IGNORES: string[];
export declare const UNUSED_VARS: Record<string, string | boolean>;

/** The family's generated-output ignores, plus the app's own. */
export declare function ignores(extra?: string[]): Preset;

export interface ReactAppOptions {
  /** Default `["src/**\/*.{ts,tsx}"]`. */
  files?: string[];
  /** `native` drops react-refresh, adds `__DEV__` and allows `require()` of assets. Default `web`. */
  platform?: "web" | "native";
  globals?: Linter.Globals;
}
export declare function reactApp(options?: ReactAppOptions): Preset;

/** Default `["*.{js,mjs,cjs,ts,mts,cts}", "scripts/**\/*.{js,mjs,cjs,ts,mts,cts}"]`. */
export declare function node(options?: { files?: string[] }): Preset;

/** Default `["e2e/**\/*.{ts,js,mjs}", "playwright.config.ts"]`. */
export declare function e2e(options?: { files?: string[] }): Preset;
