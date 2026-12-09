/**
 * Custom hook for managing hover delete button visibility
 * Used by topology items (nodes, links, etc.) to show/hide delete buttons with delay
 */

import { useState, useEffect } from "react";

interface UseHoverDeleteOptions {
  isHovered: boolean;
  isSelected: boolean;
  enabled?: boolean; // Whether the delete button should be shown at all
  delay?: number; // Delay in ms before hiding the button (default: 500)
}

interface UseHoverDeleteReturn {
  showDeleteButton: boolean;
  deleteButtonProps: {
    onMouseEnter: () => void;
    onMouseLeave: () => void;
  };
}

/**
 * Hook to manage hover delete button visibility with delay
 *
 * @param options - Configuration options
 * @returns Object with showDeleteButton flag and props to spread on delete button
 *
 * @example
 * const { showDeleteButton, deleteButtonProps } = useHoverDelete({
 *   isHovered,
 *   isSelected,
 *   enabled: interactionMode === 'select'
 * });
 *
 * {showDeleteButton && (
 *   <button {...deleteButtonProps} onClick={handleDelete}>×</button>
 * )}
 */
export function useHoverDelete(options: UseHoverDeleteOptions): UseHoverDeleteReturn {
  const { isHovered, isSelected, enabled = true, delay = 500 } = options;

  const [isButtonHovered, setIsButtonHovered] = useState(false);
  // True while the button lingers after the item stopped being active, until the hide delay elapses
  const [lingering, setLingering] = useState(false);

  const isActive = (isHovered || isSelected || isButtonHovered) && enabled;

  // Track activity changes during render: show immediately when active, linger when it ends
  const [wasActive, setWasActive] = useState(isActive);
  if (wasActive !== isActive) {
    setWasActive(isActive);
    setLingering(!isActive);
  }

  // Delay hiding the button once it is no longer active
  useEffect(() => {
    if (!lingering) return;
    const timeout = setTimeout(() => setLingering(false), delay);
    return () => clearTimeout(timeout);
  }, [lingering, delay]);

  return {
    showDeleteButton: isActive || lingering,
    deleteButtonProps: {
      onMouseEnter: () => setIsButtonHovered(true),
      onMouseLeave: () => setIsButtonHovered(false),
    },
  };
}
