// copied from kast-config v0.12.1: eslint/index.js
// update with scripts/sync-kast-config.sh
// Flat-config presets for the kast-dev apps. Each function returns a config
// array for eslint's defineConfig(); the README explains the rule choices.
import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import tseslint from "typescript-eslint";
import { globalIgnores } from "eslint/config";

// Build, test and tool output across the family: generated, not authored.
export const IGNORES = [
  "**/dist",
  "**/dist-e2e",
  "**/.e2e-dist",
  "**/coverage",
  "**/deps",
  "**/playwright-report",
  "**/test-results",
  "**/.expo",
  "**/web-build",
  ".claude",
];

// A leading underscore marks a binding kept for its position or shape: a
// callback parameter the signature forces, a skipped tuple slot, a caught
// error deliberately dropped.
export const UNUSED_VARS = {
  argsIgnorePattern: "^_",
  varsIgnorePattern: "^_",
  caughtErrorsIgnorePattern: "^_",
  destructuredArrayIgnorePattern: "^_",
  ignoreRestSiblings: true,
};

// An inner array in `files` matches only paths that match every pattern in it.
const only = (files, kind) => files.map((glob) => [glob, kind]);
const TS = "**/*.{ts,tsx,mts,cts}";

function base(files) {
  return [
    { files, extends: [js.configs.recommended] },
    { files: only(files, TS), extends: [tseslint.configs.recommended] },
    { files: only(files, TS), rules: { "@typescript-eslint/no-unused-vars": ["error", UNUSED_VARS] } },
  ];
}

export function ignores(extra = []) {
  return [globalIgnores([...IGNORES, ...extra])];
}

// React application source. The hooks rules are the plugin's full
// recommended-latest set, React Compiler checks included.
export function reactApp({ files = ["src/**/*.{ts,tsx}"], platform = "web", globals: extraGlobals = {} } = {}) {
  const native = platform === "native";
  return [
    ...base(files),
    {
      files,
      extends: [reactHooks.configs.flat["recommended-latest"], ...(native ? [] : [reactRefresh.configs.vite])],
      languageOptions: {
        ecmaVersion: 2022,
        // React Native provides the browser-ish timers, fetch and console,
        // plus __DEV__; there is no DOM outside its web build.
        globals: { ...globals.browser, ...(native ? { __DEV__: "readonly" } : {}), ...extraGlobals },
      },
    },
    ...(native
      ? [
          {
            files: only(files, TS),
            rules: {
              // `require('./x.png')` is how Metro bundles a static asset.
              "@typescript-eslint/no-require-imports": [
                "error",
                { allow: ["\\.(png|jpe?g|gif|webp|svg|ttf|otf|mp3|wav|json)$"] },
              ],
            },
          },
        ]
      : []),
  ];
}

// Node-side files: build and test configs, scripts.
export function node({ files = ["*.{js,mjs,cjs,ts,mts,cts}", "scripts/**/*.{js,mjs,cjs,ts,mts,cts}"] } = {}) {
  return [
    ...base(files),
    { files, languageOptions: { ecmaVersion: "latest", globals: globals.node } },
    { files: only(files, "**/*.cjs"), languageOptions: { sourceType: "commonjs" } },
  ];
}

// Playwright specs and fixtures: Node-side, plus page.evaluate() bodies that
// run in the page. Playwright's fixture API needs an empty destructuring
// pattern, and its `use` callback is not a React hook.
export function e2e({ files = ["e2e/**/*.{ts,js,mjs}", "playwright.config.ts"] } = {}) {
  return [
    ...base(files),
    {
      files,
      plugins: { "react-hooks": reactHooks },
      languageOptions: { ecmaVersion: "latest", globals: { ...globals.node, ...globals.browser } },
      rules: {
        "no-empty-pattern": "off",
        "react-hooks/rules-of-hooks": "off",
      },
    },
  ];
}
