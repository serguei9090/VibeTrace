import type React from "react";
import { useId } from "react";

export interface LabeledFieldProps {
  /** Programmatic label text bound to the control via htmlFor (WCAG 2.2 SC 1.3.1 & SC 3.3.2). */
  label: string;
  /** Optional explicit ID; auto-generated via useId() when omitted. */
  id?: string;
  /** Render the label visually hidden (.sr-only) while remaining available to screen readers. */
  visuallyHidden?: boolean;
  labelClassName?: string;
  labelStyle?: React.CSSProperties;
  containerClassName?: string;
  containerStyle?: React.CSSProperties;
  children: (id: string) => React.ReactNode;
}

export function LabeledField({
  label,
  id,
  visuallyHidden = false,
  labelClassName,
  labelStyle,
  containerClassName,
  containerStyle,
  children,
}: LabeledFieldProps) {
  const generatedId = useId();
  const fieldId = id ?? generatedId;

  const computedLabelClass = visuallyHidden
    ? labelClassName
      ? `sr-only ${labelClassName}`
      : "sr-only"
    : labelClassName;

  if (containerClassName || containerStyle) {
    return (
      <div className={containerClassName} style={containerStyle}>
        <label htmlFor={fieldId} className={computedLabelClass} style={labelStyle}>
          {label}
        </label>
        {children(fieldId)}
      </div>
    );
  }

  return (
    <>
      <label htmlFor={fieldId} className={computedLabelClass} style={labelStyle}>
        {label}
      </label>
      {children(fieldId)}
    </>
  );
}
