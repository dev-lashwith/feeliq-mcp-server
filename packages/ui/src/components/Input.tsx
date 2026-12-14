import React from "react";

interface FieldWrapperProps {
  id: string;
  label?: React.ReactNode;
  hint?: React.ReactNode;
  error?: React.ReactNode;
  containerClassName?: string;
  children: React.ReactNode;
}

function FieldWrapper({
  id,
  label,
  hint,
  error,
  containerClassName = "",
  children,
}: FieldWrapperProps) {
  return (
    <div className={`fq-field ${containerClassName}`.trim()}>
      {label ? (
        <label htmlFor={id} className="fq-label">
          {label}
        </label>
      ) : null}
      {children}
      {error ? (
        <p id={`${id}-error`} className="fq-field-error" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="fq-hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

function getDescribedBy(id: string, error?: React.ReactNode, hint?: React.ReactNode): string | undefined {
  if (error) return `${id}-error`;
  if (hint) return `${id}-hint`;
  return undefined;
}

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: React.ReactNode;
  hint?: React.ReactNode;
  error?: React.ReactNode;
  leftAddon?: React.ReactNode;
  rightAddon?: React.ReactNode;
  containerClassName?: string;
}

/**
 * Accessible text input with optional label, hint, validation error, and inline addons.
 */
export const Input = React.forwardRef<HTMLInputElement, InputProps>(function Input(
  {
    id,
    label,
    hint,
    error,
    leftAddon,
    rightAddon,
    containerClassName,
    className = "",
    ...rest
  },
  ref
) {
  const generatedId = React.useId();
  const fieldId = id || generatedId;
  const controlClasses = [
    "fq-control",
    leftAddon ? "fq-control-has-left" : "",
    rightAddon ? "fq-control-has-right" : "",
    error ? "fq-control-error" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <FieldWrapper
      id={fieldId}
      label={label}
      hint={hint}
      error={error}
      containerClassName={containerClassName}
    >
      <div className="fq-input-wrap">
        {leftAddon ? <span className="fq-input-addon-left">{leftAddon}</span> : null}
        <input
          ref={ref}
          id={fieldId}
          aria-invalid={error ? true : undefined}
          aria-describedby={getDescribedBy(fieldId, error, hint)}
          className={controlClasses}
          {...rest}
        />
        {rightAddon ? <span className="fq-input-addon-right">{rightAddon}</span> : null}
      </div>
    </FieldWrapper>
  );
});

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  label?: React.ReactNode;
  hint?: React.ReactNode;
  error?: React.ReactNode;
  options?: SelectOption[];
  placeholder?: string;
  containerClassName?: string;
}

/**
 * Accessible select control accepting either an `options` array or `<option>` children.
 */
export const Select = React.forwardRef<HTMLSelectElement, SelectProps>(function Select(
  {
    id,
    label,
    hint,
    error,
    options,
    placeholder,
    containerClassName,
    className = "",
    children,
    ...rest
  },
  ref
) {
  const generatedId = React.useId();
  const fieldId = id || generatedId;
  const controlClasses = ["fq-control", error ? "fq-control-error" : "", className]
    .filter(Boolean)
    .join(" ");

  return (
    <FieldWrapper
      id={fieldId}
      label={label}
      hint={hint}
      error={error}
      containerClassName={containerClassName}
    >
      <select
        ref={ref}
        id={fieldId}
        aria-invalid={error ? true : undefined}
        aria-describedby={getDescribedBy(fieldId, error, hint)}
        className={controlClasses}
        {...rest}
      >
        {placeholder ? (
          <option value="" disabled>
            {placeholder}
          </option>
        ) : null}
        {options
          ? options.map((opt) => (
              <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                {opt.label}
              </option>
            ))
          : children}
      </select>
    </FieldWrapper>
  );
});

export interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: React.ReactNode;
  hint?: React.ReactNode;
  error?: React.ReactNode;
  mono?: boolean;
  containerClassName?: string;
}

/**
 * Accessible multi-line textarea with optional monospace mode for JSON/CIDR editing.
 */
export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  {
    id,
    label,
    hint,
    error,
    mono = false,
    containerClassName,
    className = "",
    ...rest
  },
  ref
) {
  const generatedId = React.useId();
  const fieldId = id || generatedId;
  const controlClasses = [
    "fq-control",
    "fq-textarea",
    mono ? "fq-mono" : "",
    error ? "fq-control-error" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <FieldWrapper
      id={fieldId}
      label={label}
      hint={hint}
      error={error}
      containerClassName={containerClassName}
    >
      <textarea
        ref={ref}
        id={fieldId}
        aria-invalid={error ? true : undefined}
        aria-describedby={getDescribedBy(fieldId, error, hint)}
        className={controlClasses}
        {...rest}
      />
    </FieldWrapper>
  );
});
