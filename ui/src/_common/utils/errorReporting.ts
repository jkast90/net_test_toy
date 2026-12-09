// src/utils/errorReporting.ts
// Global error reporting

/**
 * Global error handler setup
 */
export function setupGlobalErrorHandling(): void {
  // Catch unhandled promise rejections
  window.addEventListener("unhandledrejection", function (event: PromiseRejectionEvent) {
    console.group("🚨 Unhandled Promise Rejection");
    console.error("Promise:", event.promise);
    console.error("Reason:", event.reason);
    console.error("Stack:", event.reason?.stack);
    console.groupEnd();

    // Prevent default browser handling
    event.preventDefault();
  });

  // Catch JavaScript errors
  window.addEventListener("error", function (event: ErrorEvent) {
    console.group("🚨 JavaScript Error");
    console.error("Message:", event.message);
    console.error("Source:", event.filename);
    console.error("Line:", event.lineno);
    console.error("Column:", event.colno);
    console.error("Error:", event.error);
    console.groupEnd();
  });
}
