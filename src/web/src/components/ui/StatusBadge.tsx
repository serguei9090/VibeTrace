import { AlertTriangle, CheckCircle2 } from "lucide-react";
import type React from "react";

export type StatusBadgeVariant = "available" | "missing";

export interface StatusBadgeProps {
  /** Semantic availability status conveyed via icon shape, text, and color (WCAG 2.2 SC 1.4.1). */
  status: StatusBadgeVariant;
  /** Optional visible label override (defaults to "Available" or "Missing"). */
  label?: string;
  className?: string;
  style?: React.CSSProperties;
}

const STATUS_CONFIG: Record<
  StatusBadgeVariant,
  {
    defaultLabel: string;
    color: string;
    background: string;
    borderColor: string;
  }
> = {
  available: {
    defaultLabel: "Available",
    color: "#6ee7b7",
    background: "rgba(16, 185, 129, 0.14)",
    borderColor: "#34d399",
  },
  missing: {
    defaultLabel: "Missing",
    color: "#fca5a5",
    background: "rgba(239, 68, 68, 0.16)",
    borderColor: "#f87171",
  },
};

export function StatusBadge({ status, label, className, style }: StatusBadgeProps) {
  const cfg = STATUS_CONFIG[status];
  const displayLabel = label ?? cfg.defaultLabel;

  return (
    <span
      data-status={status}
      className={className ? `status-badge ${className}` : "status-badge"}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 4,
        padding: "1px 6px",
        borderRadius: 999,
        fontSize: "10px",
        fontWeight: 600,
        lineHeight: 1.4,
        color: cfg.color,
        background: cfg.background,
        border: `1px solid ${cfg.borderColor}`,
        flexShrink: 0,
        whiteSpace: "nowrap",
        ...style,
      }}
    >
      {status === "available" ? (
        <CheckCircle2 size={11} aria-hidden="true" focusable="false" />
      ) : (
        <AlertTriangle size={11} aria-hidden="true" focusable="false" />
      )}
      <span>{displayLabel}</span>
    </span>
  );
}
