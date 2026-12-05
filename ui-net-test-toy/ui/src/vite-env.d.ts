/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL?: string;
  readonly VITE_CONTAINER_MANAGER_URL?: string;
  readonly VITE_COGNITO_DOMAIN?: string;
  readonly VITE_COGNITO_UI_URL?: string;
  readonly VITE_COGNITO_CLIENT_ID?: string;
}

/** Stamped in by vite.config.ts; the hash and version are the main bundle's content hash. */
declare const __BUILD_INFO__: {
  hash: string;
  time: string;
  version: string;
};

/** What the container's entrypoint writes into the page (all values are strings, DISABLE_AUTH is "true"). */
interface RuntimeConfig {
  DISABLE_AUTH?: string;
  VITE_COGNITO_DOMAIN?: string;
  VITE_COGNITO_UI_URL?: string;
  VITE_COGNITO_CLIENT_ID?: string;
}

interface Window {
  RUNTIME_CONFIG?: RuntimeConfig;
}

interface WindowEventMap {
  themeChanged: CustomEvent<{ theme: import("./_common/utils/themeManager").ThemeName }>;
}
