"use client";

import React, { useEffect, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";

export interface CodeTerminalProps {
  title?: string;
  language?: string;
  code: string;
  copyable?: boolean;
  showTrafficLights?: boolean;
  maxHeight?: number | string;
  headerActions?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
}

/**
 * Dark monospace code/output terminal block with copy-to-clipboard support.
 */
export function CodeTerminal({
  title,
  language,
  code,
  copyable = true,
  showTrafficLights = true,
  maxHeight = 420,
  headerActions,
  footer,
  className = "",
}: CodeTerminalProps) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const resolvedMaxHeight = typeof maxHeight === "number" ? `${maxHeight}px` : maxHeight;

  return (
    <div className={`fq-terminal ${className}`.trim()}>
      <div className="fq-terminal-bar">
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
          {showTrafficLights ? (
            <span className="fq-terminal-dots" aria-hidden="true">
              <span className="fq-terminal-dot" style={{ background: "#ff5f56" }} />
              <span className="fq-terminal-dot" style={{ background: "#ffbd2e" }} />
              <span className="fq-terminal-dot" style={{ background: "#27c93f" }} />
            </span>
          ) : null}
          {title ? (
            <span
              className="fq-mono"
              style={{
                fontSize: 12,
                color: "#c9d1d9",
                fontWeight: 500,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {title}
            </span>
          ) : null}
          {language ? (
            <span
              className="fq-mono"
              style={{
                fontSize: 10.5,
                color: "#8b949e",
                padding: "2px 6px",
                borderRadius: 5,
                background: "#21262d",
              }}
            >
              {language}
            </span>
          ) : null}
        </div>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          {headerActions}
          {copyable ? (
            <button
              type="button"
              onClick={handleCopy}
              aria-label={copied ? "Copied code" : "Copy code"}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                border: "1px solid #30363d",
                background: "#21262d",
                color: copied ? "#4ade80" : "#e6edf3",
                borderRadius: 7,
                padding: "4px 9px",
                fontSize: 11.5,
                fontWeight: 500,
                cursor: "pointer",
              }}
            >
              {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          ) : null}
        </div>
      </div>
      <pre className="fq-terminal-pre" style={{ maxHeight: resolvedMaxHeight }}>
        <code>{code}</code>
      </pre>
      {footer ? (
        <div style={{ borderTop: "1px solid #252c3b", padding: "10px 14px", background: "#11161f" }}>
          {footer}
        </div>
      ) : null}
    </div>
  );
}
