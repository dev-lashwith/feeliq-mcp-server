"use client";

import React from "react";
import { Maximize2, Minimize2, X } from "lucide-react";
import { Button } from "./Button";
import { useDialogBehavior } from "./useDialogBehavior";
import { clampDrawerWidth, computeDrawerWidthFromPointer } from "./drawerResize.mjs";

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  side?: "left" | "right";
  title?: React.ReactNode;
  width?: number | string;
  footer?: React.ReactNode;
  closeOnBackdrop?: boolean;
  /** Allow dragging the inner edge all the way to full viewport width (and toggling full width). */
  resizable?: boolean;
  /** Minimum pixel width when `resizable` is enabled. */
  minWidth?: number;
  /** Optional localStorage key to remember the user's custom drawer width across sessions. */
  storageKey?: string;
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
  resizable = false,
  minWidth = 360,
  storageKey,
  children,
  className = "",
}: DrawerProps) {
  const titleId = React.useId();
  const panelRef = React.useRef<HTMLDivElement | null>(null);
  const [customWidthPx, setCustomWidthPx] = React.useState<number | null>(null);
  const [isResizing, setIsResizing] = React.useState(false);

  useDialogBehavior(open, onClose);

  // Restore saved custom width cleanly on open/mount without causing SSR hydration mismatch.
  React.useEffect(() => {
    if (!open || !resizable || !storageKey || typeof window === "undefined") {
      return;
    }
    try {
      const saved = window.localStorage.getItem(storageKey);
      if (saved) {
        const parsed = Number(saved);
        if (Number.isFinite(parsed) && parsed > 0) {
          setCustomWidthPx(clampDrawerWidth(parsed, window.innerWidth, minWidth));
        }
      }
    } catch {
      // Ignore storage access errors in restricted browser contexts.
    }
  }, [open, resizable, storageKey, minWidth]);

  // Re-clamp custom width if the viewport shrinks while open.
  React.useEffect(() => {
    if (!open || !resizable || customWidthPx === null || typeof window === "undefined") {
      return;
    }
    const handleResize = () => {
      setCustomWidthPx((prev) =>
        prev === null ? null : clampDrawerWidth(prev, window.innerWidth, minWidth),
      );
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [open, resizable, customWidthPx, minWidth]);

  const persistWidth = React.useCallback(
    (nextWidth: number | null) => {
      if (!storageKey || typeof window === "undefined") return;
      try {
        if (nextWidth === null) {
          window.localStorage.removeItem(storageKey);
        } else {
          window.localStorage.setItem(storageKey, String(nextWidth));
        }
      } catch {
        // Ignore storage errors.
      }
    },
    [storageKey],
  );

  // Track pointer move/up globally while dragging the slide edge.
  React.useEffect(() => {
    if (!isResizing || !resizable || typeof window === "undefined") {
      return;
    }
    const prevUserSelect = document.body.style.userSelect;
    const prevCursor = document.body.style.cursor;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ew-resize";

    const updateFromClientX = (clientX: number) => {
      const next = computeDrawerWidthFromPointer({
        side,
        clientX,
        viewportWidth: window.innerWidth,
        minWidth,
      });
      setCustomWidthPx(next);
      return next;
    };

    const handlePointerMove = (event: PointerEvent) => {
      updateFromClientX(event.clientX);
    };

    const finishDrag = (event?: PointerEvent) => {
      setIsResizing(false);
      if (event) {
        const finalWidth = updateFromClientX(event.clientX);
        persistWidth(finalWidth);
      }
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", finishDrag);
    window.addEventListener("pointercancel", finishDrag);

    return () => {
      document.body.style.userSelect = prevUserSelect;
      document.body.style.cursor = prevCursor;
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", finishDrag);
      window.removeEventListener("pointercancel", finishDrag);
    };
  }, [isResizing, resizable, side, minWidth, persistWidth]);

  if (!open) return null;

  const viewportWidth = typeof window !== "undefined" ? window.innerWidth : 1280;
  const isFullWidth =
    resizable && customWidthPx !== null && customWidthPx >= viewportWidth - 2;

  const defaultWidthStyle = typeof width === "number" ? `${width}px` : width;
  const panelWidth =
    resizable && customWidthPx !== null
      ? isFullWidth
        ? "100vw"
        : `${customWidthPx}px`
      : defaultWidthStyle;

  const toggleFullWidth = () => {
    if (!resizable || typeof window === "undefined") return;
    if (isFullWidth) {
      setCustomWidthPx(null);
      persistWidth(null);
      return;
    }
    const full = window.innerWidth;
    setCustomWidthPx(full);
    persistWidth(full);
  };

  const handleEdgeKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (!resizable || typeof window === "undefined") return;
    const step = event.shiftKey ? 120 : 40;
    const currentPx =
      customWidthPx ??
      Math.round(panelRef.current?.getBoundingClientRect().width ?? minWidth);
    const widenKey = side === "right" ? "ArrowLeft" : "ArrowRight";
    const narrowKey = side === "right" ? "ArrowRight" : "ArrowLeft";

    if (event.key === widenKey) {
      event.preventDefault();
      const next = clampDrawerWidth(currentPx + step, window.innerWidth, minWidth);
      setCustomWidthPx(next);
      persistWidth(next);
    } else if (event.key === narrowKey) {
      event.preventDefault();
      const next = clampDrawerWidth(currentPx - step, window.innerWidth, minWidth);
      setCustomWidthPx(next);
      persistWidth(next);
    } else if (event.key === "Home") {
      event.preventDefault();
      const full = window.innerWidth;
      setCustomWidthPx(full);
      persistWidth(full);
    } else if (event.key === "End") {
      event.preventDefault();
      setCustomWidthPx(null);
      persistWidth(null);
    }
  };

  return (
    <div
      className={`fq-drawer-backdrop ${
        side === "left" ? "fq-drawer-backdrop-left" : "fq-drawer-backdrop-right"
      }`}
      role="presentation"
      onMouseDown={(event) => {
        if (closeOnBackdrop && !isResizing && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        style={{ width: panelWidth }}
        className={`fq-drawer-panel ${
          side === "left" ? "fq-drawer-panel-left" : ""
        } ${isResizing ? "fq-drawer-panel-resizing" : ""} ${
          isFullWidth ? "fq-drawer-panel-full" : ""
        } ${className}`.trim()}
      >
        {resizable ? (
          <div
            role="separator"
            tabIndex={0}
            aria-orientation="vertical"
            aria-label="Slide edge to resize drawer width"
            aria-valuemin={minWidth}
            aria-valuemax={viewportWidth}
            aria-valuenow={customWidthPx ?? undefined}
            title="Drag left or right to resize (double-click to toggle full width)"
            className={`fq-drawer-resize-handle ${
              side === "left"
                ? "fq-drawer-resize-handle-right"
                : "fq-drawer-resize-handle-left"
            } ${isResizing ? "is-active" : ""}`.trim()}
            onPointerDown={(event) => {
              event.preventDefault();
              event.stopPropagation();
              setIsResizing(true);
            }}
            onDoubleClick={(event) => {
              event.preventDefault();
              toggleFullWidth();
            }}
            onKeyDown={handleEdgeKeyDown}
          >
            <span className="fq-drawer-resize-grip" aria-hidden="true" />
          </div>
        ) : null}

        <div className="fq-dialog-header">
          <div>
            {title ? (
              <h2 id={titleId} className="fq-dialog-title">
                {title}
              </h2>
            ) : null}
          </div>
          <div className="fq-drawer-header-actions">
            {resizable ? (
              <Button
                variant="ghost"
                size="sm"
                onClick={toggleFullWidth}
                aria-label={
                  isFullWidth ? "Restore default drawer width" : "Expand drawer to full width"
                }
                title={isFullWidth ? "Restore default width" : "Slide full left"}
              >
                {isFullWidth ? (
                  <Minimize2 size={15} aria-hidden="true" />
                ) : (
                  <Maximize2 size={15} aria-hidden="true" />
                )}
              </Button>
            ) : null}
            <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close drawer">
              <X size={16} aria-hidden="true" />
            </Button>
          </div>
        </div>
        <div className="fq-dialog-body" style={{ flex: 1 }}>
          {children}
        </div>
        {footer ? <div className="fq-dialog-footer">{footer}</div> : null}
      </div>
    </div>
  );
}
