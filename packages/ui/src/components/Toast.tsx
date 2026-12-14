"use client";

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from "lucide-react";

export type ToastVariant = "info" | "success" | "warn" | "error";

export interface ToastOptions {
  title: string;
  description?: string;
  variant?: ToastVariant;
  durationMs?: number;
}

interface ToastItem extends Required<Pick<ToastOptions, "title" | "variant">> {
  id: string;
  description?: string;
}

export interface ToastContextValue {
  toast: (optionsOrTitle: ToastOptions | string, variant?: ToastVariant) => string;
  info: (title: string, description?: string) => string;
  success: (title: string, description?: string) => string;
  warn: (title: string, description?: string) => string;
  error: (title: string, description?: string) => string;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const VARIANT_META: Record<
  ToastVariant,
  { className: string; color: string; Icon: React.ComponentType<{ size?: number }> }
> = {
  info: { className: "fq-toast-info", color: "var(--color-brand)", Icon: Info },
  success: { className: "fq-toast-success", color: "var(--color-ok)", Icon: CheckCircle2 },
  warn: { className: "fq-toast-warn", color: "var(--color-warn)", Icon: AlertTriangle },
  error: { className: "fq-toast-error", color: "var(--color-err)", Icon: AlertCircle },
};

/**
 * Provides non-blocking toast notifications accessible via `useToast()`.
 */
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const timersRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  const dismiss = useCallback((id: string) => {
    const timer = timersRef.current.get(id);
    if (timer) {
      clearTimeout(timer);
      timersRef.current.delete(id);
    }
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      for (const timer of timers.values()) {
        clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  const toast = useCallback(
    (optionsOrTitle: ToastOptions | string, fallbackVariant: ToastVariant = "info"): string => {
      const opts: ToastOptions =
        typeof optionsOrTitle === "string"
          ? { title: optionsOrTitle, variant: fallbackVariant }
          : optionsOrTitle;

      const id = `toast-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const variant = opts.variant ?? "info";
      const durationMs = opts.durationMs ?? 4500;

      setItems((prev) => [...prev.slice(-4), { id, title: opts.title, description: opts.description, variant }]);

      if (durationMs > 0) {
        const timer = setTimeout(() => {
          dismiss(id);
        }, durationMs);
        timersRef.current.set(id, timer);
      }
      return id;
    },
    [dismiss]
  );

  const info = useCallback(
    (title: string, description?: string) => toast({ title, description, variant: "info" }),
    [toast]
  );
  const success = useCallback(
    (title: string, description?: string) => toast({ title, description, variant: "success" }),
    [toast]
  );
  const warn = useCallback(
    (title: string, description?: string) => toast({ title, description, variant: "warn" }),
    [toast]
  );
  const error = useCallback(
    (title: string, description?: string) => toast({ title, description, variant: "error" }),
    [toast]
  );

  return (
    <ToastContext.Provider value={{ toast, info, success, warn, error, dismiss }}>
      {children}
      <div className="fq-toast-region" aria-live="polite" aria-atomic="false">
        {items.map((item) => {
          const meta = VARIANT_META[item.variant];
          const Icon = meta.Icon;
          return (
            <div key={item.id} role="status" className={`fq-toast ${meta.className}`}>
              <span style={{ color: meta.color, marginTop: 2, flexShrink: 0 }} aria-hidden="true">
                <Icon size={17} />
              </span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: "var(--color-ink)" }}>
                  {item.title}
                </div>
                {item.description ? (
                  <div style={{ fontSize: 12, color: "var(--color-ink-muted)", marginTop: 2 }}>
                    {item.description}
                  </div>
                ) : null}
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismiss(item.id)}
                style={{
                  border: 0,
                  background: "transparent",
                  color: "var(--color-ink-soft)",
                  padding: 2,
                  cursor: "pointer",
                  display: "inline-flex",
                }}
              >
                <X size={15} aria-hidden="true" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

/**
 * Returns toast notification helpers (`toast`, `success`, `error`, `warn`, `info`, `dismiss`).
 */
export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within a ToastProvider");
  }
  return ctx;
}
