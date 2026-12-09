// Components
import { BaseDialog, DialogActions } from "../ui";

import type { FormEvent } from "react";

interface ConfirmDeleteDialogProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  itemName: string;
}

export default function ConfirmDeleteDialog({ open, onClose, onConfirm, itemName }: ConfirmDeleteDialogProps) {
  const handleSubmit = (e?: FormEvent) => {
    if (e) e.preventDefault();
    onConfirm();
  };

  const handleSave = () => {
    handleSubmit(undefined);
  };

  return (
    <BaseDialog open={open} onClose={onClose} className="popup">
      <form onSubmit={handleSubmit}>
        <h3>Confirm Delete</h3>
        <p>
          Are you sure you want to delete <strong>{itemName}</strong>?
        </p>
        <DialogActions
          onCancel={onClose}
          onSubmit={handleSave} // Form submission handled by onSubmit above
          cancelText="Cancel"
          submitText="Delete"
        />
      </form>
    </BaseDialog>
  );
}
