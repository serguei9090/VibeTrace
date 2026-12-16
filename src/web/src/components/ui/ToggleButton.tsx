import type React from "react";

export interface ToggleButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "aria-pressed"> {
  /** Whether the toggle button is currently active/pressed (WCAG 2.2 SC 4.1.2). */
  pressed: boolean;
  ref?: React.Ref<HTMLButtonElement>;
}

export function ToggleButton({
  pressed,
  type = "button",
  children,
  ref,
  ...rest
}: ToggleButtonProps) {
  return (
    <button ref={ref} type={type} aria-pressed={pressed} {...rest}>
      {children}
    </button>
  );
}

export interface ToggleGroupProps extends React.HTMLAttributes<HTMLDivElement> {
  /** Accessible label describing the group of toggle buttons. */
  label: string;
}

export function ToggleGroup({
  label,
  className = "vibe-segmented-control",
  children,
  ...rest
}: ToggleGroupProps) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: WAI-ARIA button toggle group uses role="group" without fieldset layout quirks
    <div role="group" aria-label={label} className={className} {...rest}>
      {children}
    </div>
  );
}
