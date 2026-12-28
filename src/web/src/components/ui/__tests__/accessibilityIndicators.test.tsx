import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ReactFlowProvider } from "@xyflow/react";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { FilterPanel } from "../../../features/map-room/components/FilterPanel";
import { DistrictNode } from "../../../features/map-room/components/nodes/DistrictNode";
import { VibeNode } from "../../../features/map-room/components/nodes/VibeNode";
import { TreeSidebar } from "../../../features/map-room/components/TreeSidebar";
import type { RawGraphEdge, RawGraphNode } from "../../../features/map-room/types";
import {
  getSymbolKindMeta,
  ProgressBar,
  StatusBadge,
  SYMBOL_KIND_META,
  SymbolKindBadge,
} from "../index";

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "");
  const full =
    clean.length === 3
      ? clean
          .split("")
          .map((c) => c + c)
          .join("")
      : clean;
  return [
    Number.parseInt(full.slice(0, 2), 16),
    Number.parseInt(full.slice(2, 4), 16),
    Number.parseInt(full.slice(4, 6), 16),
  ];
}

function relativeLuminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((channel) => {
    const srgb = channel / 255;
    return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(fgHex: string, bgHex: string): number {
  const l1 = relativeLuminance(fgHex);
  const l2 = relativeLuminance(bgHex);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

function blendRgbaOverHex(fgRgba: [number, number, number, number], bgHex: string): string {
  const [br, bg, bb] = hexToRgb(bgHex);
  const [fr, fg, fb, alpha] = fgRgba;
  const r = Math.round(fr * alpha + br * (1 - alpha));
  const g = Math.round(fg * alpha + bg * (1 - alpha));
  const b = Math.round(fb * alpha + bb * (1 - alpha));
  return `#${[r, g, b].map((c) => c.toString(16).padStart(2, "0")).join("")}`;
}

describe("StatusBadge (WCAG 2.2 SC 1.4.1 & 1.4.3)", () => {
  test("renders distinct icon with aria-hidden and visible Available text", () => {
    const html = renderToStaticMarkup(React.createElement(StatusBadge, { status: "available" }));
    expect(html).toContain('data-status="available"');
    expect(html).toContain("Available");
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("lucide-circle-check");
  });

  test("renders distinct icon with aria-hidden and visible Missing text", () => {
    const html = renderToStaticMarkup(React.createElement(StatusBadge, { status: "missing" }));
    expect(html).toContain('data-status="missing"');
    expect(html).toContain("Missing");
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("lucide-triangle-alert");
  });

  test("supports custom label override", () => {
    const html = renderToStaticMarkup(
      React.createElement(StatusBadge, { status: "available", label: "Indexed" })
    );
    expect(html).toContain("Indexed");
  });
});

describe("SymbolKindBadge (WCAG 2.2 SC 1.4.1 & 4.1.2)", () => {
  test("renders compact aria-hidden abbreviation paired with sr-only full kind name", () => {
    const html = renderToStaticMarkup(React.createElement(SymbolKindBadge, { kind: "function" }));
    expect(html).toContain('data-kind="function"');
    expect(html).toContain('<span aria-hidden="true">fn</span>');
    expect(html).toContain('<span class="sr-only"> function </span>');
  });

  test("uses distinct shapes and raises impl accent to #c084fc", () => {
    const implMeta = getSymbolKindMeta("impl");
    expect(implMeta.accent).toBe("#c084fc");
    expect(implMeta.shape).toBe("dashed");
    expect(implMeta.abbr).toBe("im");

    const classHtml = renderToStaticMarkup(React.createElement(SymbolKindBadge, { kind: "class" }));
    expect(classHtml).toContain('data-shape="square"');
    expect(classHtml).toContain('<span aria-hidden="true">C</span>');

    const epHtml = renderToStaticMarkup(
      React.createElement(SymbolKindBadge, { kind: "endpoint", size: "xs" })
    );
    expect(epHtml).toContain('data-shape="pill"');
    expect(epHtml).toContain("min-width:18px");
  });

  test("falls back safely for unknown symbol kinds", () => {
    const meta = getSymbolKindMeta("macro");
    expect(meta.label).toBe("macro");
    expect(meta.abbr).toBe("ma");
  });
});

describe("ProgressBar track styling (WCAG 2.2 SC 1.4.11)", () => {
  test("applies explicit var(--border-control) border and progressbar ARIA attributes", () => {
    const html = renderToStaticMarkup(
      React.createElement(ProgressBar, {
        value: 72,
        label: "Test coverage gate: 72%",
        valueText: "72% (18 of 25 symbols)",
      })
    );
    expect(html).toContain('role="progressbar"');
    expect(html).toContain('aria-valuenow="72"');
    expect(html).toContain("border:1px solid var(--border-control)");
  });
});

describe("FilterPanel SVG stroke swatches (WCAG 2.2 SC 1.4.1)", () => {
  test("renders decorative aria-hidden SVG lines with solid, dashed, and dotted stroke patterns", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        ReactFlowProvider,
        null,
        React.createElement(FilterPanel, {
          activeFilters: new Set(["function"]),
          onToggleFilter: () => {},
          activeEdgeTypes: new Set(["calls", "routes", "imports", "inherits", "defines"]),
          onToggleEdgeType: () => {},
          showPrivate: true,
          onTogglePrivate: () => {},
          impactMode: false,
          onToggleImpact: () => {},
          defaultOpen: true,
        })
      )
    );

    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain('stroke-dasharray="4 2"');
    expect(html).toContain('stroke-dasharray="1.5 2"');
    // Solid lines (calls, routes, inherits) render without stroke-dasharray
    expect(html).toContain('stroke="#38bdf8"');
    expect(html).toContain('stroke="#a78bfa"');
    expect(html).toContain('stroke="#94a3b8"');
  });
});

describe("Map Room contrast and non-color indicator integrations", () => {
  test("VibeNode dimmed state avoids opacity: 0.45 and uses semantic dimmed tokens", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        ReactFlowProvider,
        null,
        React.createElement(VibeNode, {
          id: "n-impl",
          data: {
            label: "DisplayImpl",
            qualified_name: "core::DisplayImpl",
            kind: "impl",
            signature: "impl Display for Widget",
            isDimmed: true,
          },
        })
      )
    );

    expect(html).toContain('data-dimmed="true"');
    expect(html).not.toContain("opacity:0.45");
    expect(html).toContain("var(--node-dimmed-bg, #11131d)");
    expect(html).toContain("var(--node-dimmed-text, #cbd5e1)");
    expect(html).toContain("var(--node-dimmed-subtext, #94a3b8)");
  });

  test("DistrictNode uses var(--text-dim) and hides decorative folder icon from screen readers", () => {
    const html = renderToStaticMarkup(
      React.createElement(DistrictNode, { data: { label: "src/core" } })
    );
    expect(html).toContain("color:var(--text-dim)");
    expect(html).not.toContain("rgba(255, 255, 255, 0.4)");
    expect(html).toContain('aria-hidden="true"');
  });

  test("TreeSidebar renders SymbolKindBadge instead of color-only symbol-kind-dot", () => {
    const nodes: RawGraphNode[] = [
      {
        id: "n1",
        name: "handleRequest",
        qualified_name: "api.handleRequest",
        kind: "endpoint",
        file_path: "src/api/routes.ts",
        start_line: 10,
        end_line: 40,
      },
    ];
    const edges: RawGraphEdge[] = [];
    const html = renderToStaticMarkup(
      React.createElement(TreeSidebar, {
        isOpen: true,
        onClose: () => {},
        rawNodes: nodes,
        rawEdges: edges,
        revealedNodeIds: new Set(["n1"]),
        onToggleNodeVisibility: () => {},
        onFocusNode: () => {},
        onExpandNodeConnections: () => {},
        onResetToRoots: () => {},
        showAnonymous: false,
        onToggleAnonymous: () => {},
      })
    );
    expect(html).not.toContain("symbol-kind-dot");
    // TreeSidebar builds file tree; folder starts collapsed by default, ensure source uses SymbolKindBadge
    const sidebarSrc = readFileSync(
      join(import.meta.dir, "../../../features/map-room/components/TreeSidebar.tsx"),
      "utf-8"
    );
    expect(sidebarSrc).toContain("<SymbolKindBadge");
    expect(sidebarSrc).not.toContain("symbol-kind-dot");
  });
});

describe("WCAG 2.2 contrast token verification", () => {
  test("all targeted text pairings achieve >= 4.5:1 contrast (SC 1.4.3)", () => {
    // Button fills with white text
    expect(contrastRatio("#ffffff", "#4f46e5")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#ffffff", "#7e22ce")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#ffffff", "#047857")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#ffffff", "#0369a1")).toBeGreaterThanOrEqual(4.5);

    // Group node label on --bg-dark (#090a10)
    expect(contrastRatio("#a5b4fc", "#090a10")).toBeGreaterThanOrEqual(4.5);

    // DistrictNode label (#94a3b8) on --bg-canvas (#0c0d15)
    expect(contrastRatio("#94a3b8", "#0c0d15")).toBeGreaterThanOrEqual(4.5);

    // VibeNode impl accent (#c084fc) on card surface (#171a28)
    expect(contrastRatio("#c084fc", "#171a28")).toBeGreaterThanOrEqual(4.5);

    // Dimmed VibeNode name (#cbd5e1) and signature (#94a3b8) on dimmed surface (#11131d)
    expect(contrastRatio("#cbd5e1", "#11131d")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#94a3b8", "#11131d")).toBeGreaterThanOrEqual(4.5);

    // CodeInspectorDrawer + Reveal (#c7d2fe) on rgba(99, 102, 241, 0.25) over #0f172a
    const revealBg = blendRgbaOverHex([99, 102, 241, 0.25], "#0f172a");
    expect(contrastRatio("#c7d2fe", revealBg)).toBeGreaterThanOrEqual(4.5);

    // StatusBadge text on tinted badge backgrounds
    const availBg = blendRgbaOverHex([16, 185, 129, 0.14], "#0f172a");
    const missBg = blendRgbaOverHex([239, 68, 68, 0.16], "#0f172a");
    expect(contrastRatio("#6ee7b7", availBg)).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#fca5a5", missBg)).toBeGreaterThanOrEqual(4.5);

    // Every SymbolKindBadge accent on its badge background (#0f111b)
    for (const meta of Object.values(SYMBOL_KIND_META)) {
      expect(contrastRatio(meta.accent, "#0f111b")).toBeGreaterThanOrEqual(4.5);
    }
  });

  test("all control border tokens achieve >= 3.0:1 non-text contrast (SC 1.4.11)", () => {
    // --border-control (#708096) against dark panel surfaces
    expect(contrastRatio("#708096", "#0f111b")).toBeGreaterThanOrEqual(3.0);
    expect(contrastRatio("#708096", "#16171e")).toBeGreaterThanOrEqual(3.0);
    expect(contrastRatio("#708096", "#0f172a")).toBeGreaterThanOrEqual(3.0);

    // --border-control-accent (#10b981) against dark panel surfaces
    expect(contrastRatio("#10b981", "#0f111b")).toBeGreaterThanOrEqual(3.0);
    expect(contrastRatio("#10b981", "#0f172a")).toBeGreaterThanOrEqual(3.0);
  });
});
