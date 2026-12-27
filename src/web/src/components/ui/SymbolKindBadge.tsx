import type React from "react";

export type SymbolKindShape = "rounded" | "square" | "pill" | "dashed" | "circle";

export interface SymbolKindMeta {
  /** Normalized canonical kind name announced to assistive technologies. */
  label: string;
  /** Compact 1-2 character visual abbreviation displayed alongside color and shape. */
  abbr: string;
  /** High-contrast foreground/accent hex (>= 4.5:1 on dark panels and node cards). */
  accent: string;
  /** Glow tint for highlighted graph nodes. */
  glow: string;
  /** Distinct geometric shape to differentiate symbol kinds without color. */
  shape: SymbolKindShape;
}

export const SYMBOL_KIND_META: Record<string, SymbolKindMeta> = {
  endpoint: {
    label: "endpoint",
    abbr: "EP",
    accent: "#fbbf24",
    glow: "rgba(245, 158, 11, 0.4)",
    shape: "pill",
  },
  class: {
    label: "class",
    abbr: "C",
    accent: "#c084fc",
    glow: "rgba(192, 132, 252, 0.4)",
    shape: "square",
  },
  interface: {
    label: "interface",
    abbr: "I",
    accent: "#34d399",
    glow: "rgba(52, 211, 153, 0.4)",
    shape: "pill",
  },
  trait: {
    label: "trait",
    abbr: "T",
    accent: "#34d399",
    glow: "rgba(52, 211, 153, 0.4)",
    shape: "pill",
  },
  struct: {
    label: "struct",
    abbr: "S",
    accent: "#22d3ee",
    glow: "rgba(6, 182, 212, 0.4)",
    shape: "square",
  },
  impl: {
    label: "impl",
    abbr: "im",
    accent: "#c084fc",
    glow: "rgba(192, 132, 252, 0.4)",
    shape: "dashed",
  },
  enum: {
    label: "enum",
    abbr: "E",
    accent: "#fb923c",
    glow: "rgba(251, 146, 60, 0.4)",
    shape: "square",
  },
  variable: {
    label: "variable",
    abbr: "v",
    accent: "#cbd5e1",
    glow: "rgba(148, 163, 184, 0.4)",
    shape: "circle",
  },
  module: {
    label: "module",
    abbr: "M",
    accent: "#38bdf8",
    glow: "rgba(56, 189, 248, 0.4)",
    shape: "rounded",
  },
  function: {
    label: "function",
    abbr: "fn",
    accent: "#a5b4fc",
    glow: "rgba(129, 140, 248, 0.4)",
    shape: "rounded",
  },
  method: {
    label: "method",
    abbr: "m",
    accent: "#a5b4fc",
    glow: "rgba(129, 140, 248, 0.4)",
    shape: "rounded",
  },
};

export function getSymbolKindMeta(kind?: string): SymbolKindMeta {
  const normalized = (kind || "").trim().toLowerCase();
  if (normalized && SYMBOL_KIND_META[normalized]) {
    return SYMBOL_KIND_META[normalized];
  }
  const fallbackLabel = normalized || "symbol";
  return {
    label: fallbackLabel,
    abbr: fallbackLabel.slice(0, 2),
    accent: "#a5b4fc",
    glow: "rgba(129, 140, 248, 0.4)",
    shape: "rounded",
  };
}

function getShapeStyles(shape: SymbolKindShape, accent: string): React.CSSProperties {
  switch (shape) {
    case "pill":
      return { borderRadius: 999, border: `1px solid ${accent}` };
    case "circle":
      return { borderRadius: "50%", border: `1px solid ${accent}` };
    case "square":
      return { borderRadius: 2, border: `1px solid ${accent}` };
    case "dashed":
      return { borderRadius: 4, border: `1px dashed ${accent}` };
    default:
      return { borderRadius: 4, border: `1px solid ${accent}` };
  }
}

export interface SymbolKindBadgeProps {
  /** Symbol kind (e.g. "function", "class", "endpoint", "impl"). */
  kind?: string;
  /** Compact visual sizing: "xs" (18px) for breadcrumbs, "sm" (22px) for sidebar rows. */
  size?: "xs" | "sm";
  /**
   * Whether to include visually hidden full kind name for screen readers.
   * Defaults to true so assistive technologies announce "function" instead of "fn".
   */
  announceFullKind?: boolean;
  className?: string;
  style?: React.CSSProperties;
}

export function SymbolKindBadge({
  kind,
  size = "sm",
  announceFullKind = true,
  className,
  style,
}: SymbolKindBadgeProps) {
  const meta = getSymbolKindMeta(kind);
  const shapeStyles = getShapeStyles(meta.shape, meta.accent);
  const isXs = size === "xs";

  return (
    <span
      data-kind={meta.label}
      data-shape={meta.shape}
      className={className ? `symbol-kind-badge ${className}` : "symbol-kind-badge"}
      title={meta.label}
      style={{
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        minWidth: isXs ? 18 : 22,
        height: isXs ? 16 : 18,
        padding: isXs ? "0 3px" : "0 4px",
        fontSize: isXs ? "8.5px" : "9px",
        fontWeight: 700,
        fontFamily: '"JetBrains Mono", monospace',
        lineHeight: 1,
        color: meta.accent,
        background: "rgba(15, 17, 27, 0.92)",
        flexShrink: 0,
        userSelect: "none",
        ...shapeStyles,
        ...style,
      }}
    >
      <span aria-hidden="true">{meta.abbr}</span>
      {announceFullKind && <span className="sr-only">{` ${meta.label} `}</span>}
    </span>
  );
}
