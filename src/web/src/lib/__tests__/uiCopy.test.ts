import { describe, expect, test } from "bun:test";
import { DOCS_COPY, getRelevanceBadge, MAP_ROOM_COPY, QUALITY_GATE_COPY } from "../uiCopy";

describe("getRelevanceBadge", () => {
  test("normalizes multi-result RRF scores relative to the top score", () => {
    const rrfScores = [0.0328, 0.0246, 0.015];
    expect(getRelevanceBadge(0.0328, rrfScores)).toEqual({ tier: "high", label: "High match" });
    expect(getRelevanceBadge(0.0246, rrfScores)).toEqual({ tier: "good", label: "Good match" });
    expect(getRelevanceBadge(0.015, rrfScores)).toEqual({ tier: "related", label: "Related" });
  });

  test("normalizes cosine-style scores relative to the result set", () => {
    const scores = [0.9421, 0.72, 0.4];
    expect(getRelevanceBadge(0.9421, scores)).toEqual({ tier: "high", label: "High match" });
    expect(getRelevanceBadge(0.72, scores)).toEqual({ tier: "good", label: "Good match" });
    expect(getRelevanceBadge(0.4, scores)).toEqual({ tier: "related", label: "Related" });
  });

  test("returns High match for a single positive result or tied top scores", () => {
    expect(getRelevanceBadge(0.0164, [0.0164])).toEqual({ tier: "high", label: "High match" });
    expect(getRelevanceBadge(0.5, [0.5, 0.5])).toEqual({ tier: "high", label: "High match" });
  });

  test("falls back to Related for zero, negative, or non-finite scores", () => {
    expect(getRelevanceBadge(0, [0, 0.5])).toEqual({ tier: "related", label: "Related" });
    expect(getRelevanceBadge(-0.2, [-0.2])).toEqual({ tier: "related", label: "Related" });
    expect(getRelevanceBadge(Number.NaN, [0.8])).toEqual({ tier: "related", label: "Related" });
  });
});

describe("Shared plain-language UI copy", () => {
  test("Quality Gate copy avoids internal filenames, scanner names, and AST jargon", () => {
    expect(QUALITY_GATE_COPY.subtitle).not.toMatch(/Semgrep|Gitleaks|Def-Use|Polyglot/i);
    expect(QUALITY_GATE_COPY.checkDepsLabel).toBe("Check dependency vulnerabilities");
    expect(QUALITY_GATE_COPY.formatSecurityFindingsSummary(1)).toBe("1 total finding tracked");
    expect(QUALITY_GATE_COPY.formatSecurityFindingsSummary(4)).toBe("4 total findings tracked");
    expect(QUALITY_GATE_COPY.formatActionableSplits(1)).toBe("1 Needs Review");
    expect(QUALITY_GATE_COPY.formatActionableSplits(3)).toBe("3 Need Review");
    expect(QUALITY_GATE_COPY.formatTotalSplitsSummary(1)).toBe("1 multi-route split tracked");
    expect(QUALITY_GATE_COPY.formatTotalSplitsSummary(5)).toBe("5 multi-route splits tracked");
    expect(QUALITY_GATE_COPY.formatCoverageSource("ast_call_graph")).toBe("Call-graph analysis");
    expect(QUALITY_GATE_COPY.formatCoverageSource(undefined)).toBe("Call-graph analysis");
  });

  test("Docs copy uses plain library, search, and document terms", () => {
    expect(DOCS_COPY.librariesHeading).toBe("Doc Libraries");
    expect(DOCS_COPY.refreshAll).toBe("Refresh All");
    expect(DOCS_COPY.refresh).toBe("Refresh");
    expect(DOCS_COPY.searchHeading).toBe("Documentation Search");
    expect(DOCS_COPY.scopeLabels).toEqual({ all: "All", local: "Project", global: "Shared" });
    expect(DOCS_COPY.emptyStateTitle).toBe("No matching documents found");
    expect(DOCS_COPY.formatSearchAnnouncement(2, "architecture", "local")).toBe(
      '2 matching documents found for "architecture" in Project scope.'
    );
  });

  test("Map Room copy uses plain labels", () => {
    expect(MAP_ROOM_COPY.fastRenderingLabel).toBe("Fast rendering");
    expect(MAP_ROOM_COPY.fastRenderingTooltip).not.toMatch(/WebGL|WebGPU|Batch Canvas/i);
    expect(MAP_ROOM_COPY.layoutModes.trace).toBe("Call Flow (Left to Right)");
    expect(MAP_ROOM_COPY.showUnnamedFunctions).toBe("Show unnamed functions");
    expect(MAP_ROOM_COPY.untrustedDataVariables).toBe("Untrusted data variables");
  });
});
