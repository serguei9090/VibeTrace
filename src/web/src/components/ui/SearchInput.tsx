import { Search, X } from "lucide-react";
import type React from "react";
import { IconButton } from "./IconButton";
import { LabeledField } from "./LabeledField";

export interface SearchInputProps {
  /** Accessible label bound to the input via a visually hidden <label htmlFor>. */
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  /** Accessible label for the clear button when value is non-empty. */
  clearLabel?: string;
  /** Whether to show a clear button when value is non-empty (default true). */
  clearable?: boolean;
  id?: string;
  containerClassName?: string;
  containerStyle?: React.CSSProperties;
  inputClassName?: string;
  inputStyle?: React.CSSProperties;
  iconSize?: number;
  iconStyle?: React.CSSProperties;
  clearButtonStyle?: React.CSSProperties;
}

export function SearchInput({
  label,
  value,
  onChange,
  placeholder,
  clearLabel = "Clear search",
  clearable = true,
  id,
  containerClassName,
  containerStyle,
  inputClassName = "vibe-input",
  inputStyle,
  iconSize = 14,
  iconStyle,
  clearButtonStyle,
}: SearchInputProps) {
  const showClear = clearable && value.length > 0;

  return (
    <LabeledField
      label={label}
      id={id}
      visuallyHidden
      containerClassName={containerClassName}
      containerStyle={{
        display: "flex",
        alignItems: "center",
        gap: 4,
        ...containerStyle,
      }}
    >
      {(fieldId) => (
        <>
          <div
            style={{
              position: "relative",
              flex: 1,
              minWidth: 0,
              display: "flex",
              alignItems: "center",
            }}
          >
            <Search
              size={iconSize}
              aria-hidden="true"
              style={{
                position: "absolute",
                left: 10,
                top: "50%",
                transform: "translateY(-50%)",
                color: "var(--text-dim)",
                pointerEvents: "none",
                ...iconStyle,
              }}
            />
            <input
              id={fieldId}
              type="text"
              className={inputClassName}
              placeholder={placeholder}
              value={value}
              onChange={(e) => onChange(e.target.value)}
              style={{
                width: "100%",
                ...inputStyle,
              }}
            />
          </div>
          {showClear && (
            <IconButton
              label={clearLabel}
              icon={<X size={14} />}
              onClick={() => onChange("")}
              style={{
                flexShrink: 0,
                minWidth: "var(--target-min-size)",
                minHeight: "var(--target-min-size)",
                background: "rgba(255, 255, 255, 0.06)",
                border: "1px solid var(--border-control)",
                borderRadius: "var(--radius-sm)",
                color: "var(--text-dim)",
                cursor: "pointer",
                padding: 4,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                ...clearButtonStyle,
              }}
            />
          )}
        </>
      )}
    </LabeledField>
  );
}
