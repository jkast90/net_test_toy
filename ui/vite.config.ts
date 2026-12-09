import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";
import { vitestDefaults } from "./kast-config/vitest.js";

// The build stamps its main bundle's content hash into the __BUILD_INFO__ global (shown in the footer). The
// placeholders go in at define time; the hash is only known once the bundle is written.
const HASH_PLACEHOLDER = "__BUILD_HASH_PLACEHOLDER__";
const LIVE_BUILD_PLACEHOLDER = "_LIVE_BUILD_";

const bundleHashPlugin: Plugin = {
  name: "bundle-hash",
  generateBundle(_options, bundles) {
    const jsBundle = Object.keys(bundles).find((key) => key.startsWith("assets/index-") && key.endsWith(".js"));
    // "assets/index-ABC123.js" -> "ABC123"
    const bundleHash = jsBundle?.match(/index-([A-Za-z0-9_-]+)\.js$/)?.[1];
    if (!bundleHash) {
      this.warn(`could not extract the bundle hash; bundles: ${Object.keys(bundles).join(", ")}`);
      return;
    }
    for (const bundleFile of Object.values(bundles)) {
      if (bundleFile.type === "chunk") {
        bundleFile.code = bundleFile.code
          .replaceAll(HASH_PLACEHOLDER, bundleHash)
          .replaceAll(LIVE_BUILD_PLACEHOLDER, bundleHash);
      }
    }
  },
};

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");

  return {
    plugins: [react(), bundleHashPlugin],
    resolve: {
      alias: {
        "@common": path.resolve(import.meta.dirname, "./src/_common"),
        "@auth": path.resolve(import.meta.dirname, "./src/auth"),
      },
    },
    server: {
      port: 3000,
      host: "0.0.0.0",
      allowedHosts: ["mini-pc.kast-dev.net", "localhost"],
      https:
        env.VITE_ENABLE_HTTPS === "true"
          ? {
              key: "/ssl/privkey.pem",
              cert: "/ssl/fullchain.pem",
            }
          : undefined,
      proxy: {
        "/api/rdma": {
          target: env.RDMA_API_URL || "http://127.0.0.1:8080",
          changeOrigin: true,
          rewrite: (url) => url.replace(/^\/api\/rdma(?=\/|$)/, "/api"),
        },
      },
      watch: {
        usePolling: true, // For Docker compatibility
      },
    },
    define: {
      __BUILD_INFO__: JSON.stringify({
        hash: HASH_PLACEHOLDER,
        time: new Date().toISOString(),
        version: LIVE_BUILD_PLACEHOLDER,
      }),
    },
    build: {
      sourcemap: true,
      minify: mode === "production",
      rolldownOptions: {
        output: {
          // The libraries (React, Redux, the router) change far less often than the app: their own cached chunk
          codeSplitting: { groups: [{ name: "vendor", test: /node_modules/ }] },
        },
      },
    },
    // Unit tests (yarn test): Vitest in jsdom, with Testing Library's DOM matchers. e2e/ is Playwright's.
    test: vitestDefaults({ setupFiles: ["./src/tests/setup.ts"], include: ["src/**/*.test.{ts,tsx}"] }),
  };
});
