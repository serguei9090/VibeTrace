export type DocScopeKey = "all" | "local" | "global";

export type RelevanceTier = "high" | "good" | "related";

export interface RelevanceBadgeMeta {
  tier: RelevanceTier;
  label: "High match" | "Good match" | "Related";
}

export const QUALITY_GATE_COPY = {
  subtitle: "Security, dependency, split integrity, and test coverage checks",
  checkDepsLabel: "Check dependency vulnerabilities",
  formatSecurityFindingsSummary: (totalCount: number): string =>
    `${totalCount} total ${totalCount === 1 ? "finding" : "findings"} tracked`,
  formatVerifiedSplits: (approvedCount: number): string => `${approvedCount} Verified`,
  formatActionableSplits: (issueCount: number): string =>
    `${issueCount} ${issueCount === 1 ? "Needs Review" : "Need Review"}`,
  formatTotalSplitsSummary: (totalSplits: number): string =>
    `${totalSplits} multi-route ${totalSplits === 1 ? "split" : "splits"} tracked`,
  formatCoverageSource: (source?: string | null): string => {
    if (!source || source === "ast_call_graph") {
      return "Call-graph analysis";
    }
    return source.replaceAll("_", " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
  },
} as const;

export const DOCS_COPY = {
  workspaceAriaLabel: "Documentation Workspace",
  librariesHeading: "Doc Libraries",
  refreshAll: "Refresh All",
  refresh: "Refresh",
  refreshing: "Refreshing...",
  loadingLibraries: "Loading libraries...",
  searchHeading: "Documentation Search",
  scopeLabels: {
    all: "All",
    local: "Project",
    global: "Shared",
  } satisfies Record<DocScopeKey, string>,
  docFallbackLabel: "document",
  formatFileCount: (count: number): string => (count === 1 ? "file" : "files"),
  formatSectionCount: (count: number): string => (count === 1 ? "section" : "sections"),
  formatSearchAnnouncement: (count: number, query: string, scope: DocScopeKey): string =>
    `${count} matching ${count === 1 ? "document" : "documents"} found for "${query}" in ${DOCS_COPY.scopeLabels[scope]} scope.`,
  emptyStateTitle: "No matching documents found",
  emptyStateHint: "Try broader terms or refresh your doc libraries.",
} as const;

export const MAP_ROOM_COPY = {
  fastRenderingLabel: "Fast rendering",
  fastRenderingTooltip: "Toggle hardware-accelerated graph rendering for large codebases",
  layoutModes: {
    map: "Architecture Map",
    trace: "Call Flow (Left to Right)",
    impact: "Blast Radius",
  },
  showUnnamedFunctions: "Show unnamed functions",
  untrustedDataVariables: "Untrusted data variables",
} as const;

/**
 * Normalizes a raw retrieval score relative to the returned result set into
 * a qualitative relevance label ("High match", "Good match", or "Related").
 */
export function getRelevanceBadge(score: number, allScores: readonly number[]): RelevanceBadgeMeta {
  if (!Number.isFinite(score) || score <= 0) {
    return { tier: "related", label: "Related" };
  }

  let maxScore = score;
  for (const candidate of allScores) {
    if (Number.isFinite(candidate) && candidate > maxScore) {
      maxScore = candidate;
    }
  }

  if (maxScore <= 0) {
    return { tier: "related", label: "Related" };
  }

  const ratio = score / maxScore;
  if (ratio >= 0.85) {
    return { tier: "high", label: "High match" };
  }
  if (ratio >= 0.55) {
    return { tier: "good", label: "Good match" };
  }
  return { tier: "related", label: "Related" };
}
