"use client";

import React from "react";
import { X } from "lucide-react";
import { Button } from "./Button";
import { useDialogBehavior } from "./useDialogBehavior";

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  side?: "left" | "right";
  title?: React.ReactNode;
  width?: number | string;
  footer?: React.ReactNode;
  closeOnBackdrop?: boolean;
  children?: React.ReactNode;
  className?: string;
}

/**
 * Slide-over drawer for mobile navigation menus and side inspectors.
 */
export function Drawer({
  open,
  onClose,
  side = "right",
  title,
  width = 360,
  footer,
  closeOnBackdrop = true,
  children,
  className = "",
}: DrawerProps) {
  const titleId = React.useId();

  useDialogBehavior(open, onClose);

  if (!open) return null;

  const panelWidth = typeof width === "number" ? `${width}px` : width;

  return (
    <div
      className={`fq-drawer-backdrop ${
        side === "left" ? "fq-drawer-backdrop-left" : "fq-drawer-backdrop-right"
      }`}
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
        style={{ width: panelWidth }}
        className={`fq-drawer-panel ${
          side === "left" ? "fq-drawer-panel-left" : ""
        } ${className}`.trim()}
      >
        <div className="fq-dialog-header">
          <div>
            {title ? (
              <h2 id={titleId} className="fq-dialog-title">
                {title}
              </h2>
            ) : null}
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close drawer">
            <X size={16} aria-hidden="true" />
          </Button>
        </div>
        <div className="fq-dialog-body" style={{ flex: 1 }}>
          {children}
        </div>
        {footer ? <div className="fq-dialog-footer">{footer}</div> : null}
      </div>
    </div>
  );
}
