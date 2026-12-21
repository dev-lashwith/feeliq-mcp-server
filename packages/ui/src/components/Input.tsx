import React from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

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

function getDescribedBy(
  id: string,
  error?: React.ReactNode,
  hint?: React.ReactNode,
): string | undefined {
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
export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  function Input(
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
    ref,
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
          {leftAddon ? (
            <span className="fq-input-addon-left">{leftAddon}</span>
          ) : null}
          <input
            ref={ref}
            id={fieldId}
            aria-invalid={error ? true : undefined}
            aria-describedby={getDescribedBy(fieldId, error, hint)}
            className={controlClasses}
            {...rest}
          />
          {rightAddon ? (
            <span className="fq-input-addon-right">{rightAddon}</span>
          ) : null}
        </div>
      </FieldWrapper>
    );
  },
);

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
export const Select = React.forwardRef<HTMLSelectElement, SelectProps>(
  function Select(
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
      value,
      defaultValue,
      disabled,
      multiple,
      size,
      onChange,
      ...rest
    },
    ref,
  ) {
    const generatedId = React.useId();
    const fieldId = id || generatedId;
    const nativeRef = React.useRef<HTMLSelectElement>(null);
    const triggerRef = React.useRef<HTMLButtonElement>(null);
    const menuRef = React.useRef<HTMLDivElement>(null);
    const searchRef = React.useRef({ text: "", time: 0 });
    const [open, setOpen] = React.useState(false);
    const [active, setActive] = React.useState(0);
    const [localValue, setLocalValue] = React.useState(() =>
      String(defaultValue ?? ""),
    );
    const [menuStyle, setMenuStyle] = React.useState<React.CSSProperties>({});
    React.useImperativeHandle(ref, () => nativeRef.current!, []);

    const childOptions: SelectOption[] = [];
    const collectOptions = (nodes: React.ReactNode, groupDisabled = false) => {
      React.Children.forEach(nodes, (node) => {
        if (
          !React.isValidElement<{
            value?: string;
            label?: string;
            disabled?: boolean;
            children?: React.ReactNode;
          }>(node)
        )
          return;
        if (node.type === "option") {
          childOptions.push({
            value: String(node.props.value ?? node.props.children ?? ""),
            label: node.props.label ?? String(node.props.children ?? ""),
            disabled: groupDisabled || node.props.disabled,
          });
        } else if (node.type === "optgroup" || node.type === React.Fragment) {
          collectOptions(
            node.props.children,
            groupDisabled || !!node.props.disabled,
          );
        }
      });
    };
    if (!options) collectOptions(children);
    const items = [
      ...(placeholder
        ? [{ value: "", label: placeholder, disabled: true }]
        : []),
      ...(options ?? childOptions),
    ];
    const selectedValue = value === undefined ? localValue : String(value);
    const selectedIndex = items.findIndex(
      (item) => item.value === selectedValue,
    );
    const selectedItem =
      items[selectedIndex] ?? items.find((item) => !item.disabled);

    const positionMenu = React.useCallback(() => {
      const rect = triggerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const below = window.innerHeight - rect.bottom - 12;
      const above = rect.top - 12;
      const upwards = below < 180 && above > below;
      const available = Math.max(60, upwards ? above : below);
      setMenuStyle({
        position: "fixed",
        left: Math.max(
          8,
          Math.min(rect.left, window.innerWidth - rect.width - 8),
        ),
        width: Math.min(rect.width, window.innerWidth - 16),
        maxHeight: Math.min(280, available),
        ...(upwards
          ? { bottom: window.innerHeight - rect.top + 6 }
          : { top: rect.bottom + 6 }),
      });
    }, []);

    React.useEffect(() => {
      if (!open) return;
      positionMenu();
      const onPointerDown = (event: PointerEvent) => {
        const target = event.target as Node;
        if (
          !triggerRef.current?.contains(target) &&
          !menuRef.current?.contains(target)
        )
          setOpen(false);
      };
      window.addEventListener("resize", positionMenu);
      window.addEventListener("scroll", positionMenu, true);
      document.addEventListener("pointerdown", onPointerDown);
      return () => {
        window.removeEventListener("resize", positionMenu);
        window.removeEventListener("scroll", positionMenu, true);
        document.removeEventListener("pointerdown", onPointerDown);
      };
    }, [open, positionMenu]);

    React.useEffect(() => {
      if (open)
        menuRef.current
          ?.querySelector(`[data-index="${active}"]`)
          ?.scrollIntoView({ block: "nearest" });
    }, [active, open]);

    React.useEffect(() => {
      const form = nativeRef.current?.form;
      if (!form) return;
      const reset = () => {
        window.setTimeout(
          () => setLocalValue(nativeRef.current?.value ?? ""),
          0,
        );
      };
      form.addEventListener("reset", reset);
      return () => form.removeEventListener("reset", reset);
    }, []);

    const showMenu = () => {
      positionMenu();
      setActive(
        selectedIndex >= 0 && !items[selectedIndex].disabled
          ? selectedIndex
          : Math.max(
              0,
              items.findIndex((item) => !item.disabled),
            ),
      );
      setOpen(true);
    };
    const choose = (index: number) => {
      const item = items[index];
      if (!item || item.disabled) return;
      if (nativeRef.current && nativeRef.current.value !== item.value) {
        nativeRef.current.value = item.value;
        setLocalValue(item.value);
        nativeRef.current.dispatchEvent(new Event("change", { bubbles: true }));
      }
      setOpen(false);
      triggerRef.current?.focus();
    };
    const move = (direction: number) => {
      let next = active;
      for (let count = 0; count < items.length; count++) {
        next = (next + direction + items.length) % items.length;
        if (!items[next].disabled) {
          setActive(next);
          break;
        }
      }
    };
    const onKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>) => {
      if (event.key === "Escape" && open) {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
        return;
      }
      if (event.key === "Tab") {
        setOpen(false);
        return;
      }
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (!open) showMenu();
        else move(event.key === "ArrowDown" ? 1 : -1);
      } else if (event.key === "Home" || event.key === "End") {
        event.preventDefault();
        if (!open) showMenu();
        const enabled = items
          .map((item, index) => (item.disabled ? -1 : index))
          .filter((index) => index >= 0);
        setActive(
          (event.key === "Home" ? enabled[0] : enabled[enabled.length - 1]) ??
            0,
        );
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (open) choose(active);
        else showMenu();
      } else if (
        event.key.length === 1 &&
        !event.ctrlKey &&
        !event.metaKey &&
        !event.altKey
      ) {
        const now = Date.now();
        const search =
          (now - searchRef.current.time < 600 ? searchRef.current.text : "") +
          event.key.toLowerCase();
        searchRef.current = { text: search, time: now };
        const match = items.findIndex(
          (item) =>
            !item.disabled && item.label.toLowerCase().startsWith(search),
        );
        if (match >= 0) {
          event.preventDefault();
          if (!open) showMenu();
          setActive(match);
        }
      }
    };

    // Keep native multi-select controls for the distinct multi-selection interaction.
    if (multiple || (size !== undefined && size > 1)) {
      return (
        <FieldWrapper
          id={fieldId}
          label={label}
          hint={hint}
          error={error}
          containerClassName={containerClassName}
        >
          <select
            ref={nativeRef}
            id={fieldId}
            className={`fq-control ${className}`}
            value={value}
            defaultValue={defaultValue}
            disabled={disabled}
            multiple={multiple}
            size={size}
            onChange={onChange}
            {...rest}
          >
            {placeholder ? (
              <option value="" disabled>
                {placeholder}
              </option>
            ) : null}
            {options
              ? options.map((opt) => (
                  <option
                    key={opt.value}
                    value={opt.value}
                    disabled={opt.disabled}
                  >
                    {opt.label}
                  </option>
                ))
              : children}
          </select>
        </FieldWrapper>
      );
    }

    return (
      <FieldWrapper
        id={fieldId}
        label={label}
        hint={hint}
        error={error}
        containerClassName={containerClassName}
      >
        <select
          ref={nativeRef}
          tabIndex={-1}
          aria-hidden="true"
          className="fq-select-native"
          value={value}
          defaultValue={defaultValue}
          disabled={disabled}
          onChange={(event) => {
            setLocalValue(event.target.value);
            onChange?.(event);
          }}
          onInvalid={(event) => {
            event.preventDefault();
            triggerRef.current?.focus();
          }}
          {...rest}
        >
          {placeholder ? (
            <option value="" disabled>
              {placeholder}
            </option>
          ) : null}
          {options
            ? options.map((opt) => (
                <option
                  key={opt.value}
                  value={opt.value}
                  disabled={opt.disabled}
                >
                  {opt.label}
                </option>
              ))
            : children}
        </select>
        <button
          ref={triggerRef}
          id={fieldId}
          type="button"
          role="combobox"
          aria-label={rest["aria-label"]}
          aria-labelledby={rest["aria-labelledby"]}
          aria-describedby={
            rest["aria-describedby"] ?? getDescribedBy(fieldId, error, hint)
          }
          aria-invalid={error ? true : undefined}
          aria-expanded={open}
          aria-controls={open ? `${fieldId}-listbox` : undefined}
          aria-activedescendant={
            open ? `${fieldId}-option-${active}` : undefined
          }
          disabled={disabled}
          className={`fq-control fq-select-trigger ${error ? "fq-control-error" : ""} ${className}`}
          onClick={() => (open ? setOpen(false) : showMenu())}
          onKeyDown={onKeyDown}
          onBlur={() => setOpen(false)}
        >
          <span className="fq-select-value">
            {selectedItem?.label ?? placeholder ?? "Select an option"}
          </span>
          <ChevronDown size={16} aria-hidden="true" />
        </button>
        {open && typeof document !== "undefined"
          ? createPortal(
              <div
                ref={menuRef}
                id={`${fieldId}-listbox`}
                className="fq-select-menu"
                role="listbox"
                aria-labelledby={fieldId}
                style={menuStyle}
                onMouseDown={(event) => event.preventDefault()}
              >
                {items.map((item, index) => (
                  <div
                    key={`${item.value}-${index}`}
                    id={`${fieldId}-option-${index}`}
                    data-index={index}
                    role="option"
                    aria-selected={index === selectedIndex}
                    aria-disabled={item.disabled || undefined}
                    className={`fq-select-option ${index === active ? "is-active" : ""} ${index === selectedIndex ? "is-selected" : ""}`}
                    onPointerMove={() => {
                      if (!item.disabled) setActive(index);
                    }}
                    onClick={() => choose(index)}
                  >
                    <span>{item.label}</span>
                    {index === selectedIndex ? (
                      <Check size={15} aria-hidden="true" />
                    ) : null}
                  </div>
                ))}
              </div>,
              document.body,
            )
          : null}
      </FieldWrapper>
    );
  },
);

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
export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  function Textarea(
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
    ref,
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
  },
);
