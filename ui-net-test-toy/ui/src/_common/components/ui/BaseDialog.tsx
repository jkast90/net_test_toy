import { useEffect } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import DialogBanner from "./DialogBanner";
import dialogCss from "../../styles/Dialog.module.css";

interface BaseDialogProps {
  open: boolean;
  onClose: () => void;
  children?: ReactNode;
  className?: string;
  "data-testid"?: string;
}

export default function BaseDialog({
  open,
  onClose,
  children,
  className = "",
  "data-testid": testId = undefined,
}: BaseDialogProps) {
  // Escape key handler
  useEffect(() => {
    if (!open) return;

    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };

    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [open, onClose]);

  if (!open) return null;

  const dialog = (
    <div className={dialogCss.overlay}>
      <div className={`${dialogCss.dialog} ${className}`} data-testid={testId}>
        <DialogBanner />
        {children}
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
