import type React from "react";

export interface ProgressBarProps {
  /** Current progress value. */
  value: number;
  /** Minimum value (default 0). */
  min?: number;
  /** Maximum value (default 100). */
  max?: number;
  /** Accessible label for the progressbar (WCAG 2.2 SC 4.1.2). */
  label: string;
  /** Optional human-readable text alternative for aria-valuetext. */
  valueText?: string;
  /** Fill color for the inner progress indicator. */
  fillColor?: string;
  className?: string;
  trackStyle?: React.CSSProperties;
  fillStyle?: React.CSSProperties;
}

export function ProgressBar({
  value,
  min = 0,
  max = 100,
  label,
  valueText,
  fillColor = "#10b981",
  className,
  trackStyle,
  fillStyle,
}: ProgressBarProps) {
  const clamped = Math.max(min, Math.min(max, value));
  const range = max - min;
  const pct = range > 0 ? ((clamped - min) / range) * 100 : 0;

  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={clamped}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuetext={valueText}
      className={className}
      style={{
        height: 8,
        borderRadius: 4,
        background: "rgba(255, 255, 255, 0.08)",
        border: "1px solid var(--border-control)",
        overflow: "hidden",
        ...trackStyle,
      }}
    >
      <div
        style={{
          width: `${pct}%`,
          height: "100%",
          background: fillColor,
          transition: "width 0.3s ease",
          ...fillStyle,
        }}
      />
    </div>
  );
}
