import {
  CheckCircle2,
  Compass,
  ExternalLink,
  FileCode2,
  GitFork,
  ShieldAlert,
  ShieldCheck,
  TestTube2,
} from "lucide-react";
import type React from "react";
import { useId, useMemo, useState } from "react";
import {
  AccessibleTabPanel,
  AccessibleTabs,
  ApprovalComposer,
  getTabElementId,
  getTabPanelElementId,
  SECURITY_DISPOSITION_OPTIONS,
  SearchInput,
  ToggleButton,
  ToggleGroup,
  useFilterAnnouncement,
} from "../../../components/ui";
import type {
  SecurityFindingUI,
  UnifiedReviewReportUI,
  UntestedSymbolUI,
} from "../../map-room/types";

export interface SplitItemUI {
  node_id: string;
  symbol: string;
  qualified_name: string;
  file_path: string;
  start_line: number;
  end_line: number;
  code_hash: string;
  branches_count: number;
  branches?: string[];
  status: string;
  rationale?: string | null;
}

interface DashboardTriageTablesProps {
  report: UnifiedReviewReportUI;
  allSplits: SplitItemUI[];
  allSecurityFindings: SecurityFindingUI[];
  onRefresh: () => void;
  onApproveSplit: (
    split: SplitItemUI,
    status: "approved" | "risk",
    rationale: string
  ) => Promise<void>;
  onApproveSecurity: (finding: SecurityFindingUI, tag: string, rationale: string) => Promise<void>;
  onInspectSymbolOnMap: (symbol: string, filePath?: string) => void;
}

type TriageTab = "security" | "splits" | "coverage" | "checklist";

export const DashboardTriageTables: React.FC<DashboardTriageTablesProps> = ({
  report,
  allSplits,
  allSecurityFindings,
  onApproveSplit,
  onApproveSecurity,
  onInspectSymbolOnMap,
}) => {
  const [activeTab, setActiveTab] = useState<TriageTab>("coverage");
  const [searchQuery, setSearchQuery] = useState("");
  const [splitFilter, setSplitFilter] = useState<"all" | "actionable">("all");
  const [secFilter, setSecFilter] = useState<"all" | "actionable">("all");
  const [secCategoryFilter, setSecCategoryFilter] = useState<string>("all");
  const [expandedSplitKey, setExpandedSplitKey] = useState<string | null>(null);
  const [expandedSecurityId, setExpandedSecurityId] = useState<string | null>(null);
  const tabPrefix = useId();

  const untestedList: UntestedSymbolUI[] = report.coverage_gate?.untested_symbols || [];

  const filteredUntested = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return untestedList;
    return untestedList.filter(
      (u) => u.symbol.toLowerCase().includes(q) || u.file_path.toLowerCase().includes(q)
    );
  }, [untestedList, searchQuery]);

  const filteredSplits = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allSplits.filter((s) => {
      if (splitFilter === "actionable" && s.status === "APPROVED") return false;
      if (!q) return true;
      return (
        s.qualified_name.toLowerCase().includes(q) ||
        s.symbol.toLowerCase().includes(q) ||
        s.file_path.toLowerCase().includes(q)
      );
    });
  }, [allSplits, splitFilter, searchQuery]);

  const filteredSecurity = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allSecurityFindings.filter((f) => {
      if (secFilter === "actionable" && f.status === "APPROVED") return false;
      if (secCategoryFilter !== "all" && f.category !== secCategoryFilter) return false;
      if (!q) return true;
      return (
        f.title.toLowerCase().includes(q) ||
        f.cwe_id.toLowerCase().includes(q) ||
        f.file_path.toLowerCase().includes(q) ||
        f.category.toLowerCase().includes(q)
      );
    });
  }, [allSecurityFindings, secFilter, secCategoryFilter, searchQuery]);

  const filterStatusMessage = useMemo(() => {
    if (activeTab === "coverage") {
      if (filteredUntested.length === 0) {
        return searchQuery.trim()
          ? "No untested symbols match the current filter."
          : "0 untested symbols.";
      }
      return `Showing ${filteredUntested.length} untested ${filteredUntested.length === 1 ? "symbol" : "symbols"}.`;
    }
    if (activeTab === "splits") {
      const qualifier = splitFilter === "actionable" ? "unapproved " : "";
      if (filteredSplits.length === 0) {
        return `No ${qualifier}architectural splits match the current filter.`;
      }
      return `Showing ${filteredSplits.length} ${qualifier}architectural ${filteredSplits.length === 1 ? "split" : "splits"}.`;
    }
    if (activeTab === "security") {
      const qualifiers = [
        secFilter === "actionable" ? "unapproved" : "",
        secCategoryFilter === "package_cve" ? "CVE" : "",
      ]
        .filter(Boolean)
        .join(" ");
      const prefix = qualifiers ? `${qualifiers} ` : "";
      if (filteredSecurity.length === 0) {
        return `No ${prefix}security findings match the current filter.`;
      }
      return `Showing ${filteredSecurity.length} ${prefix}security ${filteredSecurity.length === 1 ? "finding" : "findings"}.`;
    }
    return "";
  }, [
    activeTab,
    filteredUntested.length,
    filteredSplits.length,
    filteredSecurity.length,
    searchQuery,
    splitFilter,
    secFilter,
    secCategoryFilter,
  ]);

  useFilterAnnouncement(filterStatusMessage, {
    enabled: activeTab !== "checklist",
    changeKey: `${searchQuery}|${splitFilter}|${secFilter}|${secCategoryFilter}`,
  });

  return (
    <div className="glass-panel dashboard-triage-container">
      {/* Sub-navigation bar */}
      <div className="dashboard-triage-bar">
        <AccessibleTabs
          label="Quality Gate Triage Categories"
          idPrefix={tabPrefix}
          activeId={activeTab}
          onChange={(tab) => {
            setActiveTab(tab);
            setExpandedSplitKey(null);
            setExpandedSecurityId(null);
          }}
          className="dashboard-triage-tabs"
          tabClassName="vibe-btn vibe-btn-sm"
          activeTabClassName="vibe-btn-active"
          tabs={[
            {
              id: "coverage",
              label: (
                <>
                  <TestTube2 size={14} color="#fbbf24" aria-hidden="true" />
                  Untested Symbols ({untestedList.length})
                </>
              ),
            },
            {
              id: "splits",
              label: (
                <>
                  <GitFork size={14} color="#a78bfa" aria-hidden="true" />
                  Architectural Splits ({allSplits.length})
                </>
              ),
            },
            {
              id: "security",
              label: (
                <>
                  <ShieldAlert size={14} color="#34d399" aria-hidden="true" />
                  Security, IaC & Secrets ({allSecurityFindings.length})
                </>
              ),
            },
            {
              id: "checklist",
              label: (
                <>
                  <CheckCircle2 size={14} color="#38bdf8" aria-hidden="true" />
                  AI Remediation Checklist ({report.actions_required?.length || 0})
                </>
              ),
            },
          ]}
        />

        {/* Search & Quick Filter */}
        <div className="dashboard-triage-controls">
          {activeTab === "splits" && (
            <ToggleGroup
              label="Filter architectural splits"
              className="vibe-segmented-control vibe-segmented-control-sm"
            >
              <ToggleButton
                pressed={splitFilter === "all"}
                className={`vibe-segment-btn ${splitFilter === "all" ? "active" : ""}`}
                onClick={() => setSplitFilter("all")}
              >
                All ({allSplits.length})
              </ToggleButton>
              <ToggleButton
                pressed={splitFilter === "actionable"}
                className={`vibe-segment-btn ${splitFilter === "actionable" ? "active" : ""}`}
                onClick={() => setSplitFilter("actionable")}
              >
                Unapproved ({allSplits.filter((s) => s.status !== "APPROVED").length})
              </ToggleButton>
            </ToggleGroup>
          )}

          {activeTab === "security" && (
            <ToggleGroup
              label="Filter security findings"
              className="vibe-segmented-control vibe-segmented-control-sm"
            >
              <ToggleButton
                pressed={secFilter === "all"}
                className={`vibe-segment-btn ${secFilter === "all" ? "active" : ""}`}
                onClick={() => setSecFilter("all")}
              >
                All ({allSecurityFindings.length})
              </ToggleButton>
              <ToggleButton
                pressed={secFilter === "actionable"}
                className={`vibe-segment-btn ${secFilter === "actionable" ? "active" : ""}`}
                onClick={() => setSecFilter("actionable")}
              >
                Unapproved ({allSecurityFindings.filter((f) => f.status !== "APPROVED").length})
              </ToggleButton>
              <ToggleButton
                pressed={secCategoryFilter === "package_cve"}
                className={`vibe-segment-btn ${secCategoryFilter === "package_cve" ? "active" : ""}`}
                onClick={() =>
                  setSecCategoryFilter(secCategoryFilter === "package_cve" ? "all" : "package_cve")
                }
                title="Toggle OSV Dependency CVEs Only"
              >
                CVEs ({allSecurityFindings.filter((f) => f.category === "package_cve").length})
              </ToggleButton>
            </ToggleGroup>
          )}

          <SearchInput
            label="Filter symbols or files"
            placeholder="Filter symbols or files..."
            clearLabel="Clear triage filter"
            value={searchQuery}
            onChange={setSearchQuery}
            iconSize={13}
            containerClassName="dashboard-triage-search"
            inputStyle={{
              minHeight: "var(--control-height-sm)",
              fontSize: "0.75rem",
              paddingLeft: "1.875rem",
            }}
          />
        </div>
      </div>

      {/* Tab Content Area */}
      <AccessibleTabPanel
        id={getTabPanelElementId(tabPrefix, activeTab)}
        labelledBy={getTabElementId(tabPrefix, activeTab)}
        scrollable
        style={{ flex: 1, padding: "14px 18px", minWidth: 0, overflowY: "auto" }}
      >
        {activeTab === "coverage" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {filteredUntested.length === 0 ? (
              <div
                style={{
                  padding: "36px",
                  textAlign: "center",
                  color: "#6ee7b7",
                  fontSize: "0.8125rem",
                }}
              >
                ✅ All target symbols in this scope are covered by tests!
              </div>
            ) : (
              <ul
                // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                role="list"
                className="dashboard-untested-grid vibe-semantic-list"
                aria-label="Untested symbols"
              >
                {filteredUntested.slice(0, 120).map((u) => (
                  <li
                    key={`${u.file_path}:${u.symbol}:${u.start_line}`}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      flexWrap: "wrap",
                      padding: "8px 12px",
                      borderRadius: 8,
                      background: "rgba(255, 255, 255, 0.03)",
                      border: "1px solid rgba(255, 255, 255, 0.07)",
                      gap: 10,
                      minWidth: 0,
                    }}
                  >
                    <div style={{ minWidth: 0, flex: "1 1 140px" }}>
                      <h3
                        className="dashboard-symbol-text"
                        style={{
                          margin: 0,
                          fontSize: "0.78125rem",
                          fontWeight: 600,
                          color: "#f8fafc",
                        }}
                      >
                        {u.symbol}
                      </h3>
                      <div
                        className="dashboard-symbol-text"
                        style={{
                          fontSize: "0.6875rem",
                          color: "var(--text-dim)",
                        }}
                      >
                        {u.file_path}:L{u.start_line}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="vibe-btn vibe-btn-sm"
                      aria-label={`Inspect on Map: ${u.symbol}`}
                      onClick={() => onInspectSymbolOnMap(u.symbol, u.file_path)}
                      title="Open in Map Room and focus symbol"
                    >
                      <Compass size={12} color="#818cf8" aria-hidden="true" />
                      Inspect on Map
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {activeTab === "splits" && (
          <ul
            // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
            role="list"
            className="vibe-semantic-list"
            aria-label="Architectural splits"
            style={{ display: "flex", flexDirection: "column", gap: 8 }}
          >
            {filteredSplits.map((sp) => {
              const isApproved = sp.status === "APPROVED";
              const key = `${sp.file_path}:${sp.qualified_name}`;
              const isExpanded = expandedSplitKey === key;
              return (
                <li
                  key={key}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    padding: "10px 14px",
                    borderRadius: 8,
                    background: isApproved
                      ? "rgba(16, 185, 129, 0.05)"
                      : "rgba(249, 115, 22, 0.09)",
                    border: `1px solid ${
                      isApproved ? "rgba(16, 185, 129, 0.22)" : "rgba(249, 115, 22, 0.35)"
                    }`,
                    gap: 10,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      flexWrap: "wrap",
                      gap: 12,
                    }}
                  >
                    <div
                      className="dashboard-symbol-text"
                      style={{ minWidth: 0, flex: "1 1 180px" }}
                    >
                      <div
                        style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}
                      >
                        <h3 style={{ margin: 0, fontSize: 13, fontWeight: 700, color: "#f8fafc" }}>
                          {sp.qualified_name}
                        </h3>
                        <span
                          style={{
                            fontSize: 10,
                            fontWeight: 700,
                            padding: "2px 6px",
                            borderRadius: 4,
                            background: isApproved
                              ? "rgba(16, 185, 129, 0.2)"
                              : "rgba(249, 115, 22, 0.25)",
                            color: isApproved ? "#6ee7b7" : "#fdba74",
                          }}
                        >
                          {sp.status} · {sp.branches_count} routes
                        </span>
                        <code style={{ fontSize: 10.5, opacity: 0.6 }}>{sp.code_hash}</code>
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 2 }}>
                        <FileCode2
                          size={11}
                          aria-hidden="true"
                          style={{ marginRight: 4, verticalAlign: "middle" }}
                        />
                        {sp.file_path}:L{sp.start_line}-{sp.end_line}
                        {sp.rationale && (
                          <span style={{ marginLeft: 10, color: "#a5b4fc" }}>
                            — "{sp.rationale}"
                          </span>
                        )}
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                      {!isApproved && !isExpanded && (
                        <button
                          type="button"
                          className="vibe-btn vibe-btn-sm vibe-btn-primary"
                          aria-label={`Approve Baseline: ${sp.qualified_name}`}
                          onClick={() => setExpandedSplitKey(key)}
                          aria-label={`Approve Baseline: ${sp.qualified_name || sp.symbol}`}
                        >
                          Approve Baseline
                        </button>
                      )}
                      <button
                        type="button"
                        className="vibe-btn vibe-btn-sm"
                        aria-label={`Map: ${sp.symbol}`}
                        onClick={() => onInspectSymbolOnMap(sp.symbol, sp.file_path)}
                        aria-label={`Map: ${sp.symbol.split(".").pop() || sp.symbol}`}
                      >
                        <ExternalLink size={12} aria-hidden="true" />
                        Map
                      </button>
                    </div>
                  </div>

                  {!isApproved && isExpanded && (
                    <ApprovalComposer
                      header={
                        <>
                          Approve SHA-256 baseline (<code>{sp.code_hash.slice(0, 8)}</code>):
                        </>
                      }
                      rationaleLabel="Approval rationale"
                      rationalePlaceholder="Explain why this architectural split baseline is approved..."
                      confirmLabel="Confirm Baseline"
                      onCancel={() => setExpandedSplitKey(null)}
                      onConfirm={async ({ rationale }) => {
                        await onApproveSplit(sp, "approved", rationale);
                        setExpandedSplitKey(null);
                      }}
                    />
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {activeTab === "security" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {filteredSecurity.length === 0 ? (
              <div
                style={{
                  padding: "36px",
                  textAlign: "center",
                  color: "#6ee7b7",
                  fontSize: 13,
                }}
              >
                <ShieldCheck
                  size={28}
                  aria-hidden="true"
                  style={{ marginBottom: 8, opacity: 0.85 }}
                />
                <div>Zero security, IaC, secret, or call-graph taint vulnerabilities detected.</div>
              </div>
            ) : (
              <ul
                // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                role="list"
                className="vibe-semantic-list"
                aria-label="Security findings"
                style={{ display: "flex", flexDirection: "column", gap: 8 }}
              >
                {filteredSecurity.map((f) => {
                  const isApproved = f.status === "APPROVED";
                  const isExpanded = expandedSecurityId === f.id;
                  return (
                    <li
                      key={f.id}
                      style={{
                        display: "flex",
                        flexDirection: "column",
                        padding: "10px 14px",
                        borderRadius: 8,
                        background: isApproved
                          ? "rgba(16, 185, 129, 0.05)"
                          : "rgba(239, 68, 68, 0.1)",
                        border: `1px solid ${
                          isApproved ? "rgba(16, 185, 129, 0.22)" : "rgba(239, 68, 68, 0.35)"
                        }`,
                        gap: 10,
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          flexWrap: "wrap",
                          gap: 12,
                        }}
                      >
                        <div
                          className="dashboard-symbol-text"
                          style={{ minWidth: 0, flex: "1 1 180px" }}
                        >
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              flexWrap: "wrap",
                              gap: 8,
                            }}
                          >
                            <span
                              style={{
                                fontSize: 10,
                                fontWeight: 700,
                                padding: "2px 6px",
                                borderRadius: 4,
                                background: "rgba(239, 68, 68, 0.25)",
                                color: "#fca5a5",
                              }}
                            >
                              {f.severity} · {f.cwe_id}
                            </span>
                            <span
                              style={{
                                fontSize: 10,
                                padding: "1px 6px",
                                borderRadius: 4,
                                background: "rgba(99, 102, 241, 0.2)",
                                color: "#c7d2fe",
                              }}
                            >
                              {f.category.replace("_", " ")}
                            </span>
                            <h3 style={{ margin: 0, fontSize: 13, fontWeight: 700 }}>{f.title}</h3>
                          </div>
                          <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 3 }}>
                            {f.file_path}:L{f.start_line} — {f.message}
                          </div>
                          {isApproved && f.rationale && (
                            <div style={{ fontSize: 11.5, color: "#94a3b8", marginTop: 4 }}>
                              Rationale: {f.rationale}
                            </div>
                          )}
                        </div>

                        <div
                          style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}
                        >
                          {isApproved ? (
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 5,
                                fontSize: 11,
                                fontWeight: 600,
                                padding: "3px 8px",
                                borderRadius: 6,
                                background: "rgba(16, 185, 129, 0.16)",
                                border: "1px solid rgba(16, 185, 129, 0.4)",
                                color: "#6ee7b7",
                              }}
                            >
                              <CheckCircle2 size={12} aria-hidden="true" />
                              <span>Approved{f.tag ? ` [${f.tag}]` : ""}</span>
                            </span>
                          ) : (
                            !isExpanded && (
                              <button
                                type="button"
                                className="vibe-btn vibe-btn-sm vibe-btn-primary"
                                aria-label={`Approve Exception: ${f.title}`}
                                onClick={() => setExpandedSecurityId(f.id)}
                              >
                                Approve Exception
                              </button>
                            )
                          )}
                          {f.symbol_name && (
                            <button
                              type="button"
                              className="vibe-btn vibe-btn-sm"
                              aria-label={`Map: ${f.symbol_name}`}
                              onClick={() => onInspectSymbolOnMap(f.symbol_name || "", f.file_path)}
                            >
                              <Compass size={12} aria-hidden="true" />
                              Map
                            </button>
                          )}
                        </div>
                      </div>

                      {!isApproved && isExpanded && (
                        <ApprovalComposer
                          dispositionOptions={SECURITY_DISPOSITION_OPTIONS}
                          defaultDisposition="risk-accepted"
                          dispositionLabel="Disposition tag"
                          rationaleLabel="Approval rationale"
                          rationalePlaceholder="Explain why this security exception is approved..."
                          confirmLabel="Confirm Approval"
                          onCancel={() => setExpandedSecurityId(null)}
                          onConfirm={async ({ rationale, tag }) => {
                            await onApproveSecurity(f, tag || "risk-accepted", rationale);
                            setExpandedSecurityId(null);
                          }}
                        />
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}

        {activeTab === "checklist" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {(report.actions_required || []).length === 0 ? (
              <div
                style={{
                  padding: "36px",
                  textAlign: "center",
                  color: "#6ee7b7",
                  fontSize: 13,
                }}
              >
                ✅ No remediation actions required — ready to commit!
              </div>
            ) : (
              <ul
                // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                role="list"
                className="vibe-semantic-list"
                aria-label="AI remediation checklist"
                style={{ display: "flex", flexDirection: "column", gap: 8 }}
              >
                {report.actions_required.map((act) => (
                  <li
                    key={act}
                    style={{
                      padding: "10px 14px",
                      borderRadius: 8,
                      background: "rgba(255, 255, 255, 0.03)",
                      border: "1px solid rgba(255, 255, 255, 0.08)",
                      fontSize: 12.5,
                      color: "#e2e8f0",
                      lineHeight: 1.45,
                    }}
                  >
                    <h3
                      style={{
                        margin: 0,
                        fontSize: "inherit",
                        fontWeight: 500,
                        lineHeight: "inherit",
                      }}
                    >
                      {act}
                    </h3>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </AccessibleTabPanel>
    </div>
  );
};
