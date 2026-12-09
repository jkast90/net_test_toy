import { useState, useEffect, type ReactNode } from "react";
import { useAuth } from "../hooks/useReduxAuth";
import { getCognitoDomain, getCognitoClientId, getAuthEnabled, getBypassEmail } from "../../_common/settings";
import EmailPromptDialog from "../../_common/components/dialogs/EmailPromptDialog";

export default function ProtectedRoute({ children }: { children: ReactNode }) {
  const { isAuthenticated, isLoading, setUserEmail } = useAuth();
  // Auth settings are read once on mount.
  const [authEnabled] = useState(getAuthEnabled);
  const [bypassEmail] = useState(getBypassEmail);
  const [emailEntered, setEmailEntered] = useState(false);
  const showEmailPrompt = !authEnabled && !bypassEmail && !emailEntered;

  useEffect(() => {
    if (!authEnabled && bypassEmail) {
      // Set the bypass email as the user email
      setUserEmail(bypassEmail);
    }
  }, [authEnabled, bypassEmail, setUserEmail]);

  const handleEmailSet = (email: string) => {
    setUserEmail(email);
    setEmailEntered(true);
  };

  console.log(
    "[ProtectedRoute] Render - authEnabled:",
    authEnabled,
    "isAuthenticated:",
    isAuthenticated,
    "isLoading:",
    isLoading,
  );

  // If auth is disabled, show email prompt if needed
  if (!authEnabled) {
    if (showEmailPrompt) {
      return <EmailPromptDialog open={true} onEmailSet={handleEmailSet} />;
    }
    // Auth is disabled and we have an email, allow access
    return <>{children}</>;
  }

  if (isLoading) {
    console.log("[ProtectedRoute] Still loading authentication state");
    return <div>Loading...</div>;
  }

  if (!isAuthenticated) {
    console.log("[ProtectedRoute] User not authenticated, redirecting to login");

    // Save current route before redirecting to login (but not for logout flows)
    const currentPath = window.location.pathname + window.location.search;
    const isLogout = currentPath.includes("_logout=true");

    if (!isLogout && currentPath !== "/" && !currentPath.startsWith("/auth")) {
      console.log("[ProtectedRoute] Saving current route before login redirect:", currentPath);
      localStorage.setItem("lastVisitedRoute", currentPath);
    } else {
      console.log("[ProtectedRoute] Not saving route (logout flow or home/auth page)");
      localStorage.removeItem("lastVisitedRoute");
    }

    const cognitoDomain = getCognitoDomain();
    const clientId = getCognitoClientId();
    const redirectUri = `${window.location.origin}/auth`;

    // Redirect to cognito UI login page
    const loginUri = `${cognitoDomain}/oauth2/authorize?client_id=${clientId}&response_type=code&scope=openid%20email&redirect_uri=${encodeURIComponent(
      redirectUri,
    )}`;

    console.log("[ProtectedRoute] Redirecting to cognito UI:", loginUri);

    // Redirect to Cognito UI login
    window.location.replace(loginUri);
    return <div>Redirecting to login...</div>;
  }

  return <>{children}</>;
}
