import axios from "axios";
import {
  CheckCircle2,
  GitFork,
  PhoneCall,
  RefreshCw,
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
} from "../../../components/ui";
import type { RawGraphNode, SecurityFindingUI, UnifiedReviewReportUI } from "../../map-room/types";
import { DashboardTriageTables, type SplitItemUI } from "./DashboardTriageTables";

interface DashboardViewProps {
  apiUrl: string;
  rawNodes: RawGraphNode[];
  onSwitchToMapAndFocus: (nodeId: string) => void;
}

const reviewCache = new Map<string, UnifiedReviewReportUI>();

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
  const fetchSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  const fetchReview = useCallback(
    async (targetScope: "changed" | "full", includeDeps: boolean, force = false) => {
      const seq = ++fetchSeqRef.current;
      abortRef.current?.abort();
      const cacheKey = `${targetScope}:${includeDeps}`;
      if (!force && reviewCache.has(cacheKey)) {
        setReport(reviewCache.get(cacheKey) || null);
        setLoading(false);
        return;
      }
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      try {
        const revRes = await axios.get<UnifiedReviewReportUI>(`${apiUrl}/api/review`, {
          params: { scope: targetScope, check_dependencies: includeDeps },
          signal: controller.signal,
        });
        if (seq !== fetchSeqRef.current) return;
        reviewCache.set(cacheKey, revRes.data);
        setReport(revRes.data);
      } catch (err) {
        if (axios.isCancel(err) || seq !== fetchSeqRef.current) return;
        // keep last report if offline
      } finally {
        if (seq === fetchSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [apiUrl]
  );

  useEffect(() => {
    fetchReview(scope, checkDeps);
    return () => {
      abortRef.current?.abort();
    };
  }, [scope, checkDeps, fetchReview]);

  const handleInspectOnMap = async (sym: string, filePath?: string) => {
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
      // ignore if offline
    }
  };

  const handleApproveSplit = async (split: SplitItemUI, status: "approved" | "risk") => {
    setActionError(null);
    try {
      await axios.post(`${apiUrl}/api/splits/approve`, {
        symbol: split.symbol,
        qualified_name: split.qualified_name,
        file_path: split.file_path,
        code_hash: split.code_hash,
        branches: split.branches || [],
        status,
        rationale: "Verified via Quality Gate Dashboard",
      });
      reviewCache.clear();
      await fetchReview(scope, checkDeps, true);
    } catch (err) {
      console.error("Failed to approve split:", err);
      setActionError(err instanceof Error ? err.message : "Failed to update split status.");
    }
  };

  const handleApproveSecurity = async (finding: SecurityFindingUI, tag: string) => {
    setActionError(null);
    try {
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
        rationale: "Accepted via Quality Gate Dashboard",
      });
      reviewCache.clear();
      await fetchReview(scope, checkDeps, true);
    } catch (err) {
      console.error("Failed to approve security finding:", err);
      setActionError(err instanceof Error ? err.message : "Failed to approve security finding.");
    }
  };

  const cg = report?.coverage_gate;
  const covPct = cg?.effective_coverage_pct ?? 100;
  const covThreshold = cg?.threshold_pct ?? 80;
  const covOk = covPct >= covThreshold;
  const secIssueCount =
    (report?.unapproved_security_count || 0) + (report?.modified_security_count || 0);
  const splitIssueCount = (report?.new_splits_count || 0) + (report?.modified_splits_count || 0);
  const allSplits: SplitItemUI[] = report?.all_splits || report?.actionable_splits || [];
  const allSecurityFindings: SecurityFindingUI[] =
    report?.all_security_findings || report?.security_findings || [];
  const totalSplits = report?.total_splits_count ?? allSplits.length;
  const approvedSplits = report?.approved_splits_count ?? totalSplits - splitIssueCount;

  return (
    <main
      aria-label="Unified AI Quality Gate Dashboard"
      style={{
        position: "absolute",
        top: 86,
        left: 16,
        right: 16,
        bottom: 16,
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
      }}
    >
      <AccessibleTabPanel
        id={getTabPanelElementId("workspace", "dashboard")}
        labelledBy={getTabElementId("workspace", "dashboard")}
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          gap: 14,
          overflow: "hidden",
        }}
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
        <div
          className="glass-panel"
          style={{
            padding: "14px 20px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 16,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            {report?.passed ? (
              <ShieldCheck size={24} color="#34d399" />
            ) : (
              <ShieldAlert size={24} color="#f97316" />
            )}
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <h1 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>
                  Unified AI Quality Gate
                </h1>
                {report && (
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
                )}
              </div>
              <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 2 }}>
                Semgrep Community + Polyglot AST · Inter-Procedural Def-Use Taint · IaC Scanner ·
                Gitleaks Entropy + DB-URI · Split Integrity · 80% Test Coverage Gate
              </div>
            </div>
          </div>

          {/* Scope & Refresh Controls */}
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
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

            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontSize: 12,
                cursor: "pointer",
                padding: "0 10px",
                height: 36,
                borderRadius: 8,
                background: "rgba(255,255,255,0.03)",
                border: "1px solid var(--border-color)",
              }}
            >
              <input
                type="checkbox"
                checked={checkDeps}
                onChange={(e) => setCheckDeps(e.target.checked)}
              />
              <span>OSV Lockfile CVEs</span>
            </label>

            <button
              type="button"
              className="vibe-btn vibe-btn-primary"
              onClick={() => fetchReview(scope, checkDeps, true)}
              disabled={loading}
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} />
              {loading ? "Scanning..." : "Re-run Gate"}
            </button>
          </div>
        </div>

        {/* 4 Executive KPI Cards */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(4, 1fr)",
            gap: 14,
          }}
        >
          {/* Card 1: Security, IaC & Git Secrets */}
          <div className="glass-panel" style={{ padding: "14px 18px" }}>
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
              <span>SECURITY, IaC & GIT SECRETS</span>
              <ShieldCheck size={15} color={secIssueCount === 0 ? "#34d399" : "#f87171"} />
            </div>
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
              {report?.total_security_count ?? allSecurityFindings.length} total findings tracked in{" "}
              <code>.vibetrace/security.toml</code>
            </div>
          </div>

          {/* Card 2: Architectural Split Integrity */}
          <div className="glass-panel" style={{ padding: "14px 18px" }}>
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
              <span>ARCHITECTURAL SPLITS</span>
              <GitFork size={15} color={splitIssueCount === 0 ? "#a78bfa" : "#fdba74"} />
            </div>
            <div
              style={{
                fontSize: 22,
                fontWeight: 700,
                color: splitIssueCount === 0 ? "#6ee7b7" : "#fdba74",
              }}
            >
              {splitIssueCount === 0
                ? `${approvedSplits} Verified`
                : `${splitIssueCount} Tripwires`}
            </div>
            <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
              {totalSplits} multi-route bifurcations hashed in <code>.vibetrace/splits.toml</code>
            </div>
          </div>

          {/* Card 3: Test Coverage Quality Gate (80%) */}
          <div className="glass-panel" style={{ padding: "14px 18px" }}>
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
              <span>TEST COVERAGE GATE ({covThreshold}%)</span>
              <TestTube2 size={15} color={covOk ? "#34d399" : "#fbbf24"} />
            </div>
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
                ({cg?.tested_symbols_count ?? 0} / {cg?.total_target_symbols ?? 0} symbols tested)
              </span>
            </div>
            <ProgressBar
              value={covPct}
              min={0}
              max={100}
              label={`Test coverage gate (threshold ${covThreshold}%)`}
              valueText={`${covPct}% (${cg?.tested_symbols_count ?? 0} of ${cg?.total_target_symbols ?? 0} symbols tested)`}
              fillColor={covOk ? "#10b981" : "#f59e0b"}
              trackStyle={{ marginTop: 8 }}
            />
          </div>

          {/* Card 4: Caller Guard & Blast Radius */}
          <div className="glass-panel" style={{ padding: "14px 18px" }}>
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
              <span>CALLER GUARD & BLAST RADIUS</span>
              <PhoneCall size={15} color="#38bdf8" />
            </div>
            <div style={{ fontSize: 22, fontWeight: 700, color: "#e0f2fe" }}>
              {report?.modified_symbols_with_callers ?? 0} Active Callers
            </div>
            <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>
              Source:{" "}
              <code>
                {cg?.coverage_source === "ast_call_graph"
                  ? "AST Call-Graph Reachability"
                  : cg?.coverage_source || "AST Call-Graph"}
              </code>
            </div>
          </div>
        </div>

        {/* Interactive Triage Tables */}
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
            <CheckCircle2 size={18} style={{ marginRight: 8 }} aria-hidden="true" />
            Running Unified AI Quality Gate scan...
          </StatusRegion>
        )}
      </AccessibleTabPanel>
    </main>
  );
};
