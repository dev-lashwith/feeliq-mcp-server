import React from "react";

export type BadgeTone = "neutral" | "brand" | "accent" | "ok" | "err" | "warn" | "success" | "danger" | "warning";

const BADGE_TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "fq-badge-neutral",
  brand: "fq-badge-brand",
  accent: "fq-badge-accent",
  ok: "fq-badge-ok",
  success: "fq-badge-ok",
  err: "fq-badge-err",
  danger: "fq-badge-err",
  warn: "fq-badge-warn",
  warning: "fq-badge-warn",
};

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
}

/**
 * Compact status pill using FeelIQ semantic tones.
 */
export function Badge({ tone = "neutral", className = "", children, ...rest }: BadgeProps) {
  return (
    <span className={`fq-badge ${BADGE_TONE_CLASSES[tone]} ${className}`.trim()} {...rest}>
      {children}
    </span>
  );
}

export type CardPadding = "none" | "sm" | "md" | "lg";

export interface CardProps extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  padding?: CardPadding;
  elevated?: boolean;
}

const BODY_PADDING_CLASSES: Record<CardPadding, string> = {
  none: "fq-card-body-none",
  sm: "fq-card-body-sm",
  md: "fq-card-body-md",
  lg: "fq-card-body-lg",
};

/**
 * Surface container card with optional header title, subtitle, and actions slot.
 */
export function Card({
  title,
  subtitle,
  actions,
  padding = "md",
  elevated = false,
  className = "",
  children,
  ...rest
}: CardProps) {
  const hasHeader = Boolean(title || subtitle || actions);
  return (
    <div
      className={`fq-card ${elevated ? "fq-card-elevated" : ""} ${className}`.trim()}
      {...rest}
    >
      {hasHeader ? (
        <div className="fq-card-header">
          <div>
            {title ? <h3 className="fq-card-title">{title}</h3> : null}
            {subtitle ? <p className="fq-card-subtitle">{subtitle}</p> : null}
          </div>
          {actions ? <div>{actions}</div> : null}
        </div>
      ) : null}
      <div className={BODY_PADDING_CLASSES[padding]}>{children}</div>
    </div>
  );
}

export interface StatCardProps extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  label: React.ReactNode;
  value: React.ReactNode;
  hint?: React.ReactNode;
  delta?: React.ReactNode;
  tone?: BadgeTone;
  icon?: React.ReactNode;
}

/**
 * Metric summary card displaying a tabular KPI value, label, optional delta badge, and icon.
 */
export function StatCard({
  label,
  value,
  hint,
  delta,
  tone = "neutral",
  icon,
  className = "",
  ...rest
}: StatCardProps) {
  return (
    <div className={`fq-stat-card ${className}`.trim()} {...rest}>
      <div className="fq-stat-top">
        <span className="fq-stat-label">{label}</span>
        {icon ? <span className="fq-stat-icon">{icon}</span> : null}
      </div>
      <div className="fq-stat-value">{value}</div>
      {hint || delta ? (
        <div className="fq-stat-foot">
          <span>{hint}</span>
          {delta ? <Badge tone={tone}>{delta}</Badge> : null}
        </div>
      ) : null}
    </div>
  );
}
