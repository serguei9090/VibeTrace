import axios from "axios";
import {
  AlertCircle,
  AlertTriangle,
  GitFork,
  PhoneCall,
  RefreshCw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  TestTube2,
} from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AccessibleTabPanel,
  getTabElementId,
  getTabPanelElementId,
  ProgressBar,
  StatusRegion,
  ToggleButton,
  ToggleGroup,
  useActionFeedback,
} from "../../../components/ui";
import { QUALITY_GATE_COPY } from "../../../lib/uiCopy";
import type { RawGraphNode, SecurityFindingUI, UnifiedReviewReportUI } from "../../map-room/types";
import { DashboardTriageTables, type SplitItemUI } from "./DashboardTriageTables";

interface DashboardViewProps {
  apiUrl: string;
  rawNodes: RawGraphNode[];
  onSwitchToMapAndFocus: (nodeId: string) => void;
}

type ReviewFetchStatus = "loading" | "ready" | "error" | "stale_error";

const reviewCache = new Map<string, UnifiedReviewReportUI>();

function formatReviewFetchError(err: unknown): string {
  if (axios.isAxiosError(err)) {
    if (err.response) {
      const status = err.response.status;
      const statusText = err.response.statusText?.trim();
      const statusLabel = statusText ? `${status} ${statusText}` : `${status}`;
      if (status >= 500) {
        return `Could not reach the review API (${statusLabel}).`;
      }
      const rawDetail =
        typeof err.response.data === "object" &&
        err.response.data !== null &&
        "detail" in err.response.data &&
        typeof (err.response.data as { detail?: unknown }).detail === "string"
          ? (err.response.data as { detail: string }).detail
          : null;
      const cleanDetail = rawDetail?.split(/\r?\n/)[0]?.trim().slice(0, 140);
      if (cleanDetail && !cleanDetail.includes("Traceback")) {
        return `Quality Gate review request failed (${statusLabel}): ${cleanDetail}`;
      }
      return `Quality Gate review request failed (${statusLabel}).`;
    }
    if (err.request) {
      return "Could not reach the review API. Check that the VibeTrace backend is running and try again.";
    }
  }
  return "Could not complete the Quality Gate scan. Please try again.";
}

function formatScanVerdict(data: UnifiedReviewReportUI): string {
  if (data.passed) {
    return "Quality Gate scan complete: passed.";
  }
  const secCount = (data.unapproved_security_count || 0) + (data.modified_security_count || 0);
  const splitCount = (data.new_splits_count || 0) + (data.modified_splits_count || 0);
  const parts: string[] = [];
  if (secCount > 0) parts.push(`${secCount} security`);
  if (splitCount > 0) parts.push(`${splitCount} split`);
  if (parts.length > 0) {
    return `Quality Gate scan complete: action required (${parts.join(", ")}).`;
  }
  return "Quality Gate scan complete: action required.";
}

export const DashboardView: React.FC<DashboardViewProps> = ({
  apiUrl,
  rawNodes,
  onSwitchToMapAndFocus,
}) => {
  const [scope, setScope] = useState<"changed" | "full">("changed");
  const [checkDeps, setCheckDeps] = useState(false);
  const [loading, setLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [report, setReport] = useState<UnifiedReviewReportUI | null>(
    () => reviewCache.get("changed:false") || null
  );
  const [fetchStatus, setFetchStatus] = useState<ReviewFetchStatus>(() =>
    reviewCache.has("changed:false") ? "ready" : "loading"
  );
  const [fetchError, setFetchError] = useState<string | null>(null);
  const reportRef = useRef<UnifiedReviewReportUI | null>(report);
  const fetchSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const hasCompletedInitialLoadRef = useRef(Boolean(report));
  const { announcePolite, runAction } = useActionFeedback();

  const fetchReview = useCallback(
    async (
      targetScope: "changed" | "full",
      includeDeps: boolean,
      force = false,
      announceLifecycle = true
    ) => {
      const seq = ++fetchSeqRef.current;
      abortRef.current?.abort();
      const cacheKey = `${targetScope}:${includeDeps}`;
      if (!force && reviewCache.has(cacheKey)) {
        const cached = reviewCache.get(cacheKey) || null;
        reportRef.current = cached;
        setReport(cached);
        setFetchError(null);
        setFetchStatus(cached ? "ready" : "loading");
        setLoading(false);
        if (cached && announceLifecycle && hasCompletedInitialLoadRef.current) {
          announcePolite(formatScanVerdict(cached));
        }
        hasCompletedInitialLoadRef.current = true;
        return;
      }
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      setFetchError(null);
      if (!reportRef.current) {
        setFetchStatus("loading");
      } else {
        setFetchStatus("ready");
        if (announceLifecycle) {
          announcePolite("Running Quality Gate scan...");
        }
      }
      try {
        const revRes = await axios.get<UnifiedReviewReportUI>(`${apiUrl}/api/review`, {
          params: { scope: targetScope, check_dependencies: includeDeps },
          signal: controller.signal,
        });
        if (seq !== fetchSeqRef.current) return;
        reviewCache.set(cacheKey, revRes.data);
        reportRef.current = revRes.data;
        setReport(revRes.data);
        setFetchError(null);
        setFetchStatus("ready");
        hasCompletedInitialLoadRef.current = true;
        if (announceLifecycle) {
          announcePolite(formatScanVerdict(revRes.data));
        }
      } catch (err) {
        if (axios.isCancel(err) || seq !== fetchSeqRef.current) return;
        const message = formatReviewFetchError(err);
        setFetchError(message);
        setFetchStatus(reportRef.current ? "stale_error" : "error");
      } finally {
        if (seq === fetchSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [apiUrl, announcePolite]
  );

  useEffect(() => {
    fetchReview(scope, checkDeps);
    return () => {
      abortRef.current?.abort();
    };
  }, [scope, checkDeps, fetchReview]);

  const handleInspectOnMap = async (sym: string, filePath?: string) => {
    setActionError(null);
    const match =
      rawNodes.find(
        (n) =>
          (n.name === sym || n.qualified_name === sym) && (!filePath || n.file_path === filePath)
      ) || rawNodes.find((n) => n.name === sym || n.qualified_name === sym);
    if (match) {
      onSwitchToMapAndFocus(match.id);
      return;
    }
    try {
      const res = await axios.get<RawGraphNode[]>(`${apiUrl}/api/search`, {
        params: { q: sym, limit: 10 },
      });
      if (Array.isArray(res.data) && res.data.length > 0) {
        const remoteMatch =
          res.data.find(
            (n) =>
              (n.name === sym || n.qualified_name === sym) &&
              (!filePath || n.file_path === filePath)
          ) ||
          res.data.find((n) => n.name === sym || n.qualified_name === sym) ||
          res.data[0];
        if (remoteMatch?.id) {
          onSwitchToMapAndFocus(remoteMatch.id);
        }
      }
    } catch {
      setActionError(
        `Could not look up "${sym}" on the architecture map. Please check your connection and try again.`
      );
    }
  };

  const handleApproveSplit = async (
    split: SplitItemUI,
    status: "approved" | "risk",
    rationale: string
  ) => {
    setActionError(null);
    let actionErr: unknown;
    await runAction(
      async () => {
        await axios.post(`${apiUrl}/api/splits/approve`, {
          symbol: split.symbol,
          qualified_name: split.qualified_name,
          file_path: split.file_path,
          code_hash: split.code_hash,
          branches: split.branches || [],
          status,
          rationale,
        });
        reviewCache.clear();
        await fetchReview(scope, checkDeps, true, false);
      },
      {
        pending: `Approving split for ${split.symbol}...`,
        success: `Approved split baseline for ${split.symbol}.`,
        announceError: false,
        onError: (err) => {
          actionErr = err;
          console.error("Failed to approve split:", err);
          setActionError(err instanceof Error ? err.message : "Failed to update split status.");
        },
      }
    );
    if (actionErr) {
      throw actionErr;
    }
  };

  const handleApproveSecurity = async (
    finding: SecurityFindingUI,
    tag: string,
    rationale: string
  ) => {
    setActionError(null);
    let actionErr: unknown;
    await runAction(
      async () => {
        await axios.post(`${apiUrl}/api/security/approve`, {
          finding_id: finding.id,
          rule_id: finding.rule_id,
          file_path: finding.file_path,
          code_hash: finding.code_hash,
          severity: finding.severity,
          category: finding.category,
          symbol_name: finding.symbol_name,
          status: "APPROVED",
          tag,
          rationale,
        });
        reviewCache.clear();
        await fetchReview(scope, checkDeps, true, false);
      },
      {
        pending: `Approving security exception for ${finding.cwe_id}...`,
        success: `Approved security exception for ${finding.cwe_id}.`,
        announceError: false,
        onError: (err) => {
          actionErr = err;
          console.error("Failed to approve security finding:", err);
          setActionError(
            err instanceof Error ? err.message : "Failed to approve security finding."
          );
        },
      }
    );
    if (actionErr) {
      throw actionErr;
    }
  };

  const isInitialLoading = !report && fetchStatus === "loading";
  const isInitialError = !report && fetchStatus === "error";
  const isStaleError = Boolean(report) && fetchStatus === "stale_error";

  const cg = report?.coverage_gate;
  const covThreshold = cg?.threshold_pct ?? 80;
  const isCovNA =
    Boolean(report) &&
    (cg?.effective_coverage_pct === null ||
      cg?.effective_coverage_pct === undefined ||
      cg?.status === "N/A");
  const covPct =
    !isCovNA && typeof cg?.effective_coverage_pct === "number" ? cg.effective_coverage_pct : null;
  const covOk = covPct !== null && covPct >= covThreshold;
  const secIssueCount =
    (report?.unapproved_security_count || 0) + (report?.modified_security_count || 0);
  const splitIssueCount = (report?.new_splits_count || 0) + (report?.modified_splits_count || 0);
  const allSplits: SplitItemUI[] = report?.all_splits || report?.actionable_splits || [];
  const allSecurityFindings: SecurityFindingUI[] =
    report?.all_security_findings || report?.security_findings || [];
  const totalSplits = report?.total_splits_count ?? allSplits.length;
  const approvedSplits = report?.approved_splits_count ?? totalSplits - splitIssueCount;
  const coverageSourceLabel = QUALITY_GATE_COPY.formatCoverageSource(cg?.coverage_source);

  return (
    <main
      id="main-content"
      tabIndex={-1}
      aria-label="Unified AI Quality Gate Dashboard"
      className="dashboard-main"
    >
      <AccessibleTabPanel
        id={getTabPanelElementId("workspace", "dashboard")}
        labelledBy={getTabElementId("workspace", "dashboard")}
        className="dashboard-panel"
      >
        <StatusRegion
          politeness="assertive"
          visuallyHidden={!actionError}
          style={
            actionError
              ? {
                  padding: "8px 14px",
                  borderRadius: 8,
                  background: "rgba(239, 68, 68, 0.15)",
                  border: "1px solid rgba(239, 68, 68, 0.4)",
                  color: "#fca5a5",
                  fontSize: 12,
                }
              : undefined
          }
        >
          {actionError || null}
        </StatusRegion>
        {/* Top Control & Verdict Bar */}
        <div className="glass-panel dashboard-verdict-bar">
          <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
            {isInitialLoading ? (
              <div
                style={{
                  width: 30,
                  height: 30,
                  borderRadius: 8,
                  background: "rgba(148, 163, 184, 0.12)",
                  border: "1px solid rgba(148, 163, 184, 0.25)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                }}
              >
                <RefreshCw size={16} color="#94a3b8" className="spin" aria-hidden="true" />
              </div>
            ) : isInitialError ? (
              <div
                style={{
                  width: 30,
                  height: 30,
                  borderRadius: 8,
                  background: "rgba(249, 115, 22, 0.12)",
                  border: "1px solid rgba(249, 115, 22, 0.25)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                }}
              >
                <ShieldAlert size={18} color="#fb923c" aria-hidden="true" />
              </div>
            ) : report?.passed ? (
              <ShieldCheck size={24} color="#34d399" aria-hidden="true" style={{ flexShrink: 0 }} />
            ) : (
              <ShieldAlert size={24} color="#f97316" aria-hidden="true" style={{ flexShrink: 0 }} />
            )}
            <div style={{ minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                <h1 style={{ margin: 0, fontSize: "1rem", fontWeight: 700 }}>
                  Unified AI Quality Gate
                </h1>
                {isInitialLoading ? (
                  <span
                    style={{
                      fontSize: "0.6875rem",
                      fontWeight: 700,
                      padding: "2px 8px",
                      borderRadius: 4,
                      background: "rgba(148, 163, 184, 0.14)",
                      color: "#cbd5e1",
                      border: "1px solid rgba(148, 163, 184, 0.3)",
                      letterSpacing: "0.04em",
                    }}
                  >
                    SCANNING
                  </span>
                ) : isInitialError ? (
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 700,
                      padding: "2px 8px",
                      borderRadius: 4,
                      background: "rgba(244, 63, 94, 0.15)",
                      color: "#fda4af",
                      border: "1px solid rgba(244, 63, 94, 0.3)",
                      letterSpacing: "0.04em",
                    }}
                  >
                    SCAN FAILED
                  </span>
                ) : (
                  report && (
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        padding: "2px 8px",
                        borderRadius: 4,
                        background: report.passed
                          ? "rgba(16, 185, 129, 0.2)"
                          : "rgba(249, 115, 22, 0.2)",
                        color: report.passed ? "#6ee7b7" : "#fdba74",
                        border: `1px solid ${
                          report.passed ? "rgba(16, 185, 129, 0.4)" : "rgba(249, 115, 22, 0.4)"
                        }`,
                      }}
                    >
                      {report.passed ? "PASS — READY TO COMMIT" : "ACTION REQUIRED"}
                    </span>
                  )
                )}
              </div>
              <div style={{ fontSize: "0.75rem", color: "var(--text-dim)", marginTop: 2 }}>
                {QUALITY_GATE_COPY.subtitle}
              </div>
            </div>
          </div>

          {/* Scope & Refresh Controls */}
          <div className="dashboard-verdict-controls">
            <ToggleGroup label="Quality Gate Scan Scope">
              <ToggleButton
                pressed={scope === "changed"}
                className={`vibe-segment-btn ${scope === "changed" ? "active" : ""}`}
                onClick={() => setScope("changed")}
              >
                Changed Code ({report?.changed_files?.length ?? 0} files)
              </ToggleButton>
              <ToggleButton
                pressed={scope === "full"}
                className={`vibe-segment-btn ${scope === "full" ? "active" : ""}`}
                onClick={() => setScope("full")}
              >
                Full Repository
              </ToggleButton>
            </ToggleGroup>

            <label className="dashboard-checkbox-label">
              <input
                type="checkbox"
                checked={checkDeps}
                onChange={(e) => setCheckDeps(e.target.checked)}
              />
              <span>{QUALITY_GATE_COPY.checkDepsLabel}</span>
            </label>

            <button
              type="button"
              className="vibe-btn vibe-btn-primary"
              onClick={() => fetchReview(scope, checkDeps, true)}
              disabled={loading}
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} aria-hidden="true" />
              {loading ? "Scanning..." : "Re-run Gate"}
            </button>
          </div>
        </div>

        {/* Stale-data warning banner when a refresh fails after a previous scan succeeded */}
        {isStaleError && (
          <StatusRegion
            politeness="assertive"
            style={{
              padding: "10px 14px",
              borderRadius: 8,
              background: "rgba(245, 158, 11, 0.14)",
              border: "1px solid rgba(245, 158, 11, 0.4)",
              color: "#fde68a",
              fontSize: 12.5,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle size={16} color="#fbbf24" aria-hidden="true" />
              <span>
                Showing previous scan results — refresh failed:{" "}
                {fetchError || "Could not reach the review API."}
              </span>
            </div>
            <button
              type="button"
              className="vibe-btn vibe-btn-sm"
              onClick={() => fetchReview(scope, checkDeps, true)}
              disabled={loading}
            >
              <RefreshCw size={12} className={loading ? "spin" : ""} aria-hidden="true" />
              Retry
            </button>
          </StatusRegion>
        )}

        {/* 4 Executive KPI Cards */}
        <section aria-label="Quality Gate KPIs" className="dashboard-kpi-grid">
          {/* Card 1: Security, IaC & Git Secrets */}
          <div className="glass-panel dashboard-kpi-card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                fontSize: 11.5,
                color: "var(--text-dim)",
                marginBottom: 6,
              }}
            >
              <h2 className="dashboard-kpi-title">SECURITY, IaC & GIT SECRETS</h2>
              {report ? (
                <ShieldCheck
                  size={15}
                  color={secIssueCount === 0 ? "#34d399" : "#f87171"}
                  aria-hidden="true"
                />
              ) : (
                <Shield size={15} color="#64748b" aria-hidden="true" />
              )}
            </div>
            {report ? (
              <>
                <div
                  style={{
                    fontSize: 22,
                    fontWeight: 700,
                    color: secIssueCount === 0 ? "#6ee7b7" : "#f87171",
                  }}
                >
                  {secIssueCount === 0 ? "0 Unapproved" : `${secIssueCount} Actionable`}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
                  {QUALITY_GATE_COPY.formatSecurityFindingsSummary(
                    report.total_security_count ?? allSecurityFindings.length
                  )}
                </div>
              </>
            ) : (
              <>
                <div style={{ fontSize: 22, fontWeight: 700, color: "#94a3b8" }}>
                  {isInitialError ? "Unavailable" : "—"}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
                  {isInitialError ? "Waiting for a successful scan" : "Scanning repository..."}
                </div>
              </>
            )}
          </div>

          {/* Card 2: Architectural Split Integrity */}
          <div className="glass-panel dashboard-kpi-card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                fontSize: 11.5,
                color: "var(--text-dim)",
                marginBottom: 6,
              }}
            >
              <h2 className="dashboard-kpi-title">ARCHITECTURAL SPLITS</h2>
              <GitFork
                size={15}
                color={!report ? "#64748b" : splitIssueCount === 0 ? "#a78bfa" : "#fdba74"}
                aria-hidden="true"
              />
            </div>
            {report ? (
              <>
                <div
                  style={{
                    fontSize: 22,
                    fontWeight: 700,
                    color: splitIssueCount === 0 ? "#6ee7b7" : "#fdba74",
                  }}
                >
                  {splitIssueCount === 0
                    ? QUALITY_GATE_COPY.formatVerifiedSplits(approvedSplits)
                    : QUALITY_GATE_COPY.formatActionableSplits(splitIssueCount)}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
                  {QUALITY_GATE_COPY.formatTotalSplitsSummary(totalSplits)}
                </div>
              </>
            ) : (
              <>
                <div style={{ fontSize: 22, fontWeight: 700, color: "#94a3b8" }}>
                  {isInitialError ? "Unavailable" : "—"}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
                  {isInitialError ? "Waiting for a successful scan" : "Scanning repository..."}
                </div>
              </>
            )}
          </div>

          {/* Card 3: Test Coverage Quality Gate (80%) */}
          <div className="glass-panel dashboard-kpi-card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                fontSize: 11.5,
                color: "var(--text-dim)",
                marginBottom: 6,
              }}
            >
              <h2 className="dashboard-kpi-title">TEST COVERAGE GATE ({covThreshold}%)</h2>
              <TestTube2
                size={15}
                color={!report || isCovNA ? "#64748b" : covOk ? "#34d399" : "#fbbf24"}
                aria-hidden="true"
              />
            </div>
            {!report ? (
              <>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <span style={{ fontSize: 22, fontWeight: 700, color: "#94a3b8" }}>
                    {isInitialError ? "N/A" : "—"}
                  </span>
                  <span style={{ fontSize: 12, color: "var(--text-dim)" }}>
                    {isInitialError ? "(No scan data)" : "(Scanning...)"}
                  </span>
                </div>
                <ProgressBar
                  value={0}
                  min={0}
                  max={100}
                  label={`Test coverage gate (threshold ${covThreshold}%)`}
                  valueText={
                    isInitialError ? "Coverage unavailable (no scan data)" : "Scanning coverage"
                  }
                  fillColor="#475569"
                  trackStyle={{ marginTop: 8 }}
                />
              </>
            ) : isCovNA ? (
              <>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <span style={{ fontSize: 22, fontWeight: 700, color: "#94a3b8" }}>N/A</span>
                  <span style={{ fontSize: 12, color: "var(--text-dim)" }}>
                    ({cg?.tested_symbols_count ?? 0} / {cg?.total_target_symbols ?? 0} symbols in
                    scope)
                  </span>
                </div>
                <ProgressBar
                  value={0}
                  min={0}
                  max={100}
                  label={`Test coverage gate (threshold ${covThreshold}%)`}
                  valueText={`N/A (${cg?.tested_symbols_count ?? 0} / ${cg?.total_target_symbols ?? 0} symbols in scope)`}
                  fillColor="#475569"
                  trackStyle={{ marginTop: 8 }}
                />
              </>
            ) : (
              <>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <span
                    style={{
                      fontSize: 22,
                      fontWeight: 700,
                      color: covOk ? "#6ee7b7" : "#fbbf24",
                    }}
                  >
                    {covPct}%
                  </span>
                  <span style={{ fontSize: 12, color: "var(--text-dim)" }}>
                    ({cg?.tested_symbols_count ?? 0} / {cg?.total_target_symbols ?? 0} symbols
                    tested)
                  </span>
                </div>
                <ProgressBar
                  value={covPct ?? 0}
                  min={0}
                  max={100}
                  label={`Test coverage gate (threshold ${covThreshold}%)`}
                  valueText={`${covPct}% (${cg?.tested_symbols_count ?? 0} of ${cg?.total_target_symbols ?? 0} symbols tested)`}
                  fillColor={covOk ? "#10b981" : "#f59e0b"}
                  trackStyle={{ marginTop: 8 }}
                />
              </>
            )}
          </div>

          {/* Card 4: Caller Guard & Blast Radius */}
          <div className="glass-panel dashboard-kpi-card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                fontSize: 11.5,
                color: "var(--text-dim)",
                marginBottom: 6,
              }}
            >
              <h2 className="dashboard-kpi-title">CALLER GUARD & BLAST RADIUS</h2>
              <PhoneCall size={15} color={report ? "#38bdf8" : "#64748b"} aria-hidden="true" />
            </div>
            {report ? (
              <>
                <div style={{ fontSize: 22, fontWeight: 700, color: "#e0f2fe" }}>
                  {report.modified_symbols_with_callers ?? 0} Active Callers
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
                  {coverageSourceLabel}
                </div>
              </>
            ) : (
              <>
                <div style={{ fontSize: 22, fontWeight: 700, color: "#94a3b8" }}>
                  {isInitialError ? "Unavailable" : "—"}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
                  {QUALITY_GATE_COPY.formatCoverageSource()}
                </div>
              </>
            )}
          </div>
        </section>

        {/* Interactive Triage Tables / Error Recovery / Initial Loading */}
        {report ? (
          <DashboardTriageTables
            report={report}
            allSplits={allSplits}
            allSecurityFindings={allSecurityFindings}
            onRefresh={() => fetchReview(scope, checkDeps, true)}
            onApproveSplit={handleApproveSplit}
            onApproveSecurity={handleApproveSecurity}
            onInspectSymbolOnMap={handleInspectOnMap}
          />
        ) : isInitialError ? (
          <StatusRegion
            politeness="assertive"
            className="glass-panel"
            style={{
              flex: 1,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              padding: 32,
            }}
          >
            <div
              style={{
                maxWidth: 440,
                width: "100%",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                textAlign: "center",
                gap: 14,
              }}
            >
              <div
                style={{
                  width: 44,
                  height: 44,
                  borderRadius: "50%",
                  background: "rgba(244, 63, 94, 0.1)",
                  border: "1px solid rgba(244, 63, 94, 0.25)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <AlertCircle size={20} color="#fb7185" aria-hidden="true" />
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 600, color: "#f8fafc" }}>
                  Quality Gate scan failed
                </h2>
                <p
                  style={{
                    margin: 0,
                    fontSize: 12.5,
                    color: "var(--text-dim)",
                    lineHeight: 1.55,
                  }}
                >
                  {fetchError || "Could not reach the review API."}
                  <br />
                  Previous scan results are not available for this scope.
                </p>
              </div>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 10,
                  marginTop: 4,
                  flexWrap: "wrap",
                }}
              >
                <button
                  type="button"
                  className="vibe-btn vibe-btn-primary"
                  onClick={() => fetchReview(scope, checkDeps, true)}
                  disabled={loading}
                >
                  Retry Scan
                </button>
                <button
                  type="button"
                  className="vibe-btn"
                  onClick={() => setScope(scope === "changed" ? "full" : "changed")}
                  disabled={loading}
                >
                  {scope === "changed" ? "Switch to Full Repository" : "Switch to Changed Code"}
                </button>
              </div>
            </div>
          </StatusRegion>
        ) : (
          <StatusRegion
            politeness="polite"
            className="glass-panel"
            style={{
              flex: 1,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--text-dim)",
              fontSize: 13,
            }}
          >
            <RefreshCw size={16} className="spin" style={{ marginRight: 8 }} aria-hidden="true" />
            Running Unified AI Quality Gate scan...
          </StatusRegion>
        )}
      </AccessibleTabPanel>
    </main>
  );
};
