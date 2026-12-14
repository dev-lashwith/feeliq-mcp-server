"use client";

import React from "react";
import { X } from "lucide-react";
import { Button } from "./Button";
import { useDialogBehavior } from "./useDialogBehavior";

export type ModalSize = "sm" | "md" | "lg";

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: React.ReactNode;
  description?: React.ReactNode;
  size?: ModalSize;
  footer?: React.ReactNode;
  closeOnBackdrop?: boolean;
  children?: React.ReactNode;
  className?: string;
}

const SIZE_CLASSES: Record<ModalSize, string> = {
  sm: "fq-modal-sm",
  md: "fq-modal-md",
  lg: "fq-modal-lg",
};

/**
 * Accessible modal dialog with Escape-key dismissal and scroll locking.
 */
export function Modal({
  open,
  onClose,
  title,
  description,
  size = "md",
  footer,
  closeOnBackdrop = true,
  children,
  className = "",
}: ModalProps) {
  const titleId = React.useId();
  const descId = React.useId();

  useDialogBehavior(open, onClose);

  if (!open) return null;

  return (
    <div
      className="fq-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (closeOnBackdrop && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-describedby={description ? descId : undefined}
        className={`fq-modal ${SIZE_CLASSES[size]} ${className}`.trim()}
      >
        <div className="fq-dialog-header">
          <div>
            {title ? (
              <h2 id={titleId} className="fq-dialog-title">
                {title}
              </h2>
            ) : null}
            {description ? (
              <p id={descId} className="fq-dialog-description">
                {description}
              </p>
            ) : null}
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close modal">
            <X size={16} aria-hidden="true" />
          </Button>
        </div>
        <div className="fq-dialog-body">{children}</div>
        {footer ? <div className="fq-dialog-footer">{footer}</div> : null}
      </div>
    </div>
  );
}

export interface ConfirmModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "primary" | "danger";
  loading?: boolean;
  children?: React.ReactNode;
}

/**
 * Convenience confirmation dialog for destructive or impact-aware actions.
 */
export function ConfirmModal({
  open,
  onClose,
  onConfirm,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  tone = "primary",
  loading = false,
  children,
}: ConfirmModalProps) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      description={description}
      size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading}>
            {cancelLabel}
          </Button>
          <Button
            variant={tone === "danger" ? "danger" : "primary"}
            onClick={onConfirm}
            loading={loading}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {children}
    </Modal>
  );
}
