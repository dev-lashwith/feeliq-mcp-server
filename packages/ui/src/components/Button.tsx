import React from "react";
import { Loader2 } from "lucide-react";

export type ButtonVariant = "primary" | "secondary" | "dark" | "soft" | "danger" | "ghost";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  fullWidth?: boolean;
  leftIcon?: React.ReactNode;
  rightIcon?: React.ReactNode;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: "fq-btn-primary",
  secondary: "fq-btn-secondary",
  dark: "fq-btn-dark",
  soft: "fq-btn-soft",
  danger: "fq-btn-danger",
  ghost: "fq-btn-ghost",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "fq-btn-sm",
  md: "fq-btn-md",
  lg: "fq-btn-lg",
};

/**
 * Brand-aligned FeelIQ button primitive with loading state and icon slots.
 */
export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = "primary",
    size = "md",
    loading = false,
    fullWidth = false,
    leftIcon,
    rightIcon,
    className = "",
    disabled,
    type = "button",
    children,
    ...rest
  },
  ref
) {
  const classes = [
    "fq-btn",
    VARIANT_CLASSES[variant],
    SIZE_CLASSES[size],
    fullWidth ? "fq-btn-full" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={classes}
      {...rest}
    >
      {loading ? <Loader2 size={15} className="fq-spin" aria-hidden="true" /> : leftIcon}
      {children}
      {!loading ? rightIcon : null}
    </button>
  );
});
