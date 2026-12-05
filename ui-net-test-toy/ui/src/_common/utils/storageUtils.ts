// src/utils/storageUtils.ts
// Centralized localStorage operations with error handling

import logger from "./logger.ts";

/**
 * Remove item from localStorage
 */
export function removeStorageItem(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch (error) {
    logger.warn(`Failed to remove localStorage item "${key}":`, error);
  }
}

/**
 * Clear multiple storage keys
 */
export function clearStorageItems(keys: string[]): void {
  keys.forEach((key) => removeStorageItem(key));
}
