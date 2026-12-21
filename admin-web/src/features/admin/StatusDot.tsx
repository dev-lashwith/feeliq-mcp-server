"use client";

import React from "react";

export type StatusDotTone = "ok" | "warn" | "err" | "brand" | "neutral";

/**
 * Quiet inline dot + label status indicator replacing heavy pill badges across tables.
 */
export function StatusDot({
  tone = "neutral",
  label,
}: {
  tone?: StatusDotTone;
  label: React.ReactNode;
}) {
  return (
    <span className={`fq-adm-status fq-adm-status-${tone}`}>
      <span className="fq-adm-status-dot" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
