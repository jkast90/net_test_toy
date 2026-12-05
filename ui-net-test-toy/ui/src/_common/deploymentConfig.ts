// Deployment configuration: environment detection for the API and Cognito URLs.

export interface DeploymentConfig {
  apiUrl: string;
  cognitoDomain: string;
  cognitoUiUrl: string;
  clientId: string;
}

/**
 * Auto-detect the appropriate base URLs based on the current environment
 * This allows the app to work on any device without hardcoding IPs or hostnames
 */
export function getDeploymentConfig(): DeploymentConfig {
  const hostname = window.location.hostname;
  const isLocalhost = hostname === "localhost" || hostname === "127.0.0.1";

  // Determine protocol: localhost always uses HTTPS, otherwise use current protocol
  const protocol = isLocalhost ? "https:" : window.location.protocol;

  // Determine API URL based ONLY on window.location
  // Localhost always uses HTTPS on port 8443, production uses same domain as UI
  const apiUrl = isLocalhost ? `https://${hostname}:8443` : `${protocol}//${hostname}`;

  // Cognito settings: the runtime config the container writes, else the build-time env
  const runtimeConfig = window.RUNTIME_CONFIG ?? {};

  return {
    apiUrl,
    cognitoDomain: runtimeConfig.VITE_COGNITO_DOMAIN || import.meta.env.VITE_COGNITO_DOMAIN || "",
    cognitoUiUrl: runtimeConfig.VITE_COGNITO_UI_URL || import.meta.env.VITE_COGNITO_UI_URL || "",
    clientId: runtimeConfig.VITE_COGNITO_CLIENT_ID || import.meta.env.VITE_COGNITO_CLIENT_ID || "",
  };
}
