// src/utils/logger.ts
// Centralized logging utility with environment-aware controls

const isDevelopment = process.env.NODE_ENV === "development";

export type LogLevel = "debug" | "info" | "warn" | "error" | "auth" | "workspace" | "api";

interface Logger {
  debug: (message: string, ...args: unknown[]) => void;
  info: (message: string, ...args: unknown[]) => void;
  warn: (message: string, ...args: unknown[]) => void;
  error: (message: string, ...args: unknown[]) => void;
  auth: (message: string, ...args: unknown[]) => void;
  workspace: (message: string, ...args: unknown[]) => void;
  api: (message: string, ...args: unknown[]) => void;
}

export const logger: Logger = {
  debug: (message: string, ...args: unknown[]) => {
    if (isDevelopment) {
      console.log(`[DEBUG] ${message}`, ...args);
    }
  },

  info: (message: string, ...args: unknown[]) => {
    if (isDevelopment) {
      console.info(`[INFO] ${message}`, ...args);
    }
  },

  warn: (message: string, ...args: unknown[]) => {
    console.warn(`[WARN] ${message}`, ...args);
  },

  error: (message: string, ...args: unknown[]) => {
    console.error(`[ERROR] ${message}`, ...args);
  },

  // Contextual loggers for specific components
  auth: (message: string, ...args: unknown[]) => {
    if (isDevelopment) {
      console.log(`[AUTH] ${message}`, ...args);
    }
  },

  workspace: (message: string, ...args: unknown[]) => {
    if (isDevelopment) {
      console.log(`[WORKSPACE] ${message}`, ...args);
    }
  },

  api: (message: string, ...args: unknown[]) => {
    if (isDevelopment) {
      console.log(`[API] ${message}`, ...args);
    }
  },
};

export default logger;
