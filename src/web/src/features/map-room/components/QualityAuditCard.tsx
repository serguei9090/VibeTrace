import axios from "axios";
import { Check, ChevronDown, ChevronUp, ClipboardCopy, Gauge, Sparkles } from "lucide-react";
import type React from "react";
import { useEffect, useMemo, useState } from "react";
import {
  ApprovalComposer,
  Disclosure,
  QUALITY_DISPOSITION_OPTIONS,
  useActionFeedback,
} from "../../../components/ui";
import type { FunctionComplexityUI, QualityAuditReportUI, QualityFindingUI } from "../types";
import {
  filterQualityFindingsInRange,
  getCachedQualityAudit,
  invalidateQualityAuditCache,
  setCachedQualityAudit,
} from "../utils/inspectorAuditCache";

interface QualityAuditCardProps {
  apiUrl: string;
  filePath?: string;
  symbolName?: string;
  startLine?: number;
  endLine?: number;
  onActiveCountChange?: (count: number) => void;
  onHasContentChange?: (hasContent: boolean) => void;
  onLoadedChange?: (loaded: boolean) => void;
}

const SEVERITY_COLOR: Record<string, string> = {
  HIGH: "#f97316",
  MEDIUM: "#eab308",
  LOW: "#60a5fa",
  INFO: "#94a3b8",
};

const getComplexityBadge = (score: number) => {
  if (score <= 15) {
    return {
      bg: "rgba(16, 185, 129, 0.15)",
      border: "rgba(16, 185, 129, 0.4)",
      color: "#34d399",
      label: "Low (Compliant)",
    };
  }
  if (score <= 25) {
    return {
      bg: "rgba(234, 179, 8, 0.15)",
      border: "rgba(234, 179, 8, 0.4)",
      color: "#facc15",
      label: "Moderate",
    };
  }
  return {
    bg: "rgba(239, 68, 68, 0.15)",
    border: "rgba(239, 68, 68, 0.4)",
    color: "#f87171",
    label: "High (Refactor)",
  };
};

const buildFixPrompt = (f: QualityFindingUI): string =>
  [
    `Fix quality smell ${f.rule_id} (${f.severity}) "${f.title}" in ${f.file_path}:${f.start_line}-${f.end_line}.`,
    f.message,
    f.remediation_guidance ? `Guidance: ${f.remediation_guidance}` : "",
    f.compliant_snippet ? `Compliant pattern:\n${f.compliant_snippet}` : "",
  ]
    .filter(Boolean)
    .join("\n\n");

export const QualityAuditCard: React.FC<QualityAuditCardProps> = ({
  apiUrl,
  filePath,
  symbolName,
  startLine,
  endLine,
  onActiveCountChange,
  onHasContentChange,
  onLoadedChange,
}) => {
  const [report, setReport] = useState<QualityAuditReportUI | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [composingId, setComposingId] = useState<string | null>(null);
  const { runAction, copyText, isCopied } = useActionFeedback();

  useEffect(() => {
    setComposingId(null);
    if (!filePath || filePath === "external") {
      setReport(null);
      setLoaded(true);
      return;
    }

    const cached = getCachedQualityAudit(apiUrl, filePath);
    if (cached) {
      setReport(cached);
      setLoaded(true);
      return;
    }

    const controller = new AbortController();
    setLoaded(false);
    axios
      .get<QualityAuditReportUI>(`${apiUrl}/api/quality/audit`, {
        params: { file_path: filePath, threshold: 15 },
        signal: controller.signal,
      })
      .then((res) => {
        if (controller.signal.aborted) return;
        setCachedQualityAudit(apiUrl, filePath, res.data);
        setReport(res.data);
        setLoaded(true);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setReport(null);
          setLoaded(true);
        }
      });
    return () => {
      controller.abort();
    };
  }, [apiUrl, filePath]);

  // Filter complexities and findings for currently selected symbol/range if present
  const currentComplexity: FunctionComplexityUI | undefined = report
    ? symbolName
      ? report.complexities.find((c) => c.name === symbolName)
      : report.complexities.find(
          (c) =>
            startLine != null &&
            endLine != null &&
            c.start_line <= endLine &&
            c.end_line >= startLine
        )
    : undefined;

  const relevantFindings = useMemo(
    () => (report ? filterQualityFindingsInRange(report.findings, startLine, endLine) : []),
    [report, startLine, endLine]
  );

  const activeQualityCount = relevantFindings.filter((f) => f.status !== "APPROVED").length;

  useEffect(() => {
    onActiveCountChange?.(activeQualityCount);
  }, [activeQualityCount, onActiveCountChange]);

  useEffect(() => {
    onHasContentChange?.(Boolean(report));
  }, [report, onHasContentChange]);

  useEffect(() => {
    onLoadedChange?.(loaded);
  }, [loaded, onLoadedChange]);

  if (!report) return null;

  const approve = async (f: QualityFindingUI, nextRationale: string, nextTag: string) => {
    let actionErr: unknown;
    await runAction(
      async () => {
        await axios.post(`${apiUrl}/api/quality/approve`, {
          finding_id: f.id,
          rule_id: f.rule_id,
          file_path: f.file_path,
          code_hash: f.code_hash,
          severity: f.severity,
          rationale: nextRationale,
          status: "APPROVED",
          tag: nextTag,
          reviewed_by: "developer",
        });
        invalidateQualityAuditCache(apiUrl, filePath);
        if (f.file_path && f.file_path !== filePath) {
          invalidateQualityAuditCache(apiUrl, f.file_path);
        }
        setReport((prev) =>
          prev
            ? {
                ...prev,
                findings: prev.findings.map((x) =>
                  x.id === f.id
                    ? { ...x, status: "APPROVED", tag: nextTag, rationale: nextRationale }
                    : x
                ),
              }
            : null
        );
        setComposingId(null);
      },
      {
        pending: `Approving quality finding ${f.title}...`,
        success: `Approved quality finding ${f.title}.`,
        error: (_err, msg) => `Failed to approve quality finding: ${msg}`,
        onError: (err) => {
          actionErr = err;
        },
      }
    );
    if (actionErr) {
      throw actionErr;
    }
  };

  const copyPrompt = async (f: QualityFindingUI) => {
    await copyText(buildFixPrompt(f), {
      key: f.id,
      successMessage: `Copied fix prompt for ${f.title}.`,
      errorMessage: "Failed to copy fix prompt to clipboard.",
      resetDelayMs: 1500,
    });
  };

  const badge = currentComplexity
    ? getComplexityBadge(currentComplexity.cognitive_complexity)
    : null;
  const isComplexityCompliant = !currentComplexity || currentComplexity.cognitive_complexity <= 15;
  const isCleanCompliant = relevantFindings.length === 0 && isComplexityCompliant;

  if (isCleanCompliant) {
    return (
      <div
        data-testid="quality-audit-compliant-summary"
        style={{
          border: "1px solid rgba(16, 185, 129, 0.3)",
          background: "rgba(15, 23, 42, 0.75)",
          borderRadius: 8,
          padding: "7px 10px",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 6,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Gauge size={14} color="#34d399" aria-hidden="true" />
          <span style={{ fontSize: 11, fontWeight: 700, color: "#e2e8f0" }}>
            Quality & Complexity
          </span>
        </div>
        <span
          style={{
            fontSize: 10,
            padding: "2px 6px",
            borderRadius: 4,
            background: "rgba(16, 185, 129, 0.15)",
            border: "1px solid rgba(16, 185, 129, 0.4)",
            color: "#34d399",
            fontWeight: 600,
          }}
        >
          {currentComplexity
            ? `Cognitive: ${currentComplexity.cognitive_complexity} · Low (Compliant)`
            : "0 Smells · Compliant"}
        </span>
      </div>
    );
  }

  return (
    <div
      style={{
        border: "1px solid rgba(99, 102, 241, 0.35)",
        background: "rgba(15, 23, 42, 0.75)",
        borderRadius: 8,
        padding: 8,
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      {/* Executive Summary Matrix */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          borderBottom: "1px solid rgba(255, 255, 255, 0.08)",
          paddingBottom: 6,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Gauge size={14} color="#818cf8" />
          <span style={{ fontSize: 11, fontWeight: 700, color: "#e2e8f0" }}>
            Quality & Complexity Matrix
          </span>
        </div>
        {badge && currentComplexity && (
          <span
            style={{
              fontSize: 10,
              padding: "2px 6px",
              borderRadius: 4,
              background: badge.bg,
              border: `1px solid ${badge.border}`,
              color: badge.color,
              fontWeight: 600,
            }}
          >
            Cognitive: {currentComplexity.cognitive_complexity} · {badge.label}
          </span>
        )}
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr 1fr",
          gap: 6,
          fontSize: 10,
          color: "#94a3b8",
        }}
      >
        <div
          style={{
            background: "rgba(255, 255, 255, 0.03)",
            padding: "4px 6px",
            borderRadius: 4,
          }}
        >
          Functions: <strong style={{ color: "#e2e8f0" }}>{report.total_functions_audited}</strong>
        </div>
        <div
          style={{
            background: "rgba(255, 255, 255, 0.03)",
            padding: "4px 6px",
            borderRadius: 4,
          }}
        >
          High Score:{" "}
          <strong
            style={{
              color: report.high_complexity_functions > 0 ? "#f87171" : "#34d399",
            }}
          >
            {report.high_complexity_functions}
          </strong>
        </div>
        <div
          style={{
            background: "rgba(255, 255, 255, 0.03)",
            padding: "4px 6px",
            borderRadius: 4,
          }}
        >
          Smells:{" "}
          <strong
            style={{
              color: report.unapproved_count > 0 ? "#fbbf24" : "#34d399",
            }}
          >
            {relevantFindings.length}
          </strong>
        </div>
      </div>

      {/* Clean Code Findings List */}
      {relevantFindings.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {relevantFindings.map((f) => {
            const open = openId === f.id;
            const approved = f.status === "APPROVED";
            const isComposing = composingId === f.id;
            const color = SEVERITY_COLOR[f.severity] ?? "#94a3b8";
            return (
              <Disclosure
                key={f.id}
                open={open}
                onOpenChange={(next) => {
                  setOpenId(next ? f.id : null);
                  if (!next && composingId === f.id) {
                    setComposingId(null);
                  }
                }}
                closeOnEscape
              >
                {({ triggerProps, panelProps, containerProps }) => (
                  <div
                    {...containerProps}
                    style={{
                      fontSize: 11,
                      color: "#e2e8f0",
                      background: "rgba(0, 0, 0, 0.2)",
                      padding: 6,
                      borderRadius: 6,
                    }}
                  >
                    <button {...triggerProps} className="vibe-disclosure-trigger">
                      <Sparkles size={13} color={approved ? "#34d399" : color} />
                      <span style={{ color, fontWeight: 700, fontSize: 10 }}>{f.severity}</span>
                      <span
                        style={{
                          fontSize: 9,
                          padding: "1px 5px",
                          borderRadius: 4,
                          background: "rgba(99, 102, 241, 0.2)",
                          color: "#c7d2fe",
                          textTransform: "uppercase",
                        }}
                      >
                        {f.rule_id.split(":").pop() ?? f.rule_id}
                      </span>
                      <span
                        style={{
                          flex: 1,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {f.title}
                      </span>
                      {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                    </button>

                    {open && (
                      <div
                        {...panelProps}
                        style={{
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                          marginTop: 6,
                        }}
                      >
                        <div style={{ color: "#cbd5e1" }}>{f.message}</div>
                        {f.remediation_guidance && (
                          <div style={{ color: "#93c5fd", fontSize: 10 }}>
                            {f.remediation_guidance}
                          </div>
                        )}
                        {f.non_compliant_snippet && (
                          <pre
                            style={{
                              margin: 0,
                              color: "#fca5a5",
                              whiteSpace: "pre-wrap",
                              fontSize: 10,
                              background: "rgba(0,0,0,0.3)",
                              padding: 4,
                              borderRadius: 4,
                            }}
                          >
                            {f.non_compliant_snippet}
                          </pre>
                        )}
                        {f.compliant_snippet && (
                          <pre
                            style={{
                              margin: 0,
                              color: "#6ee7b7",
                              whiteSpace: "pre-wrap",
                              fontSize: 10,
                              background: "rgba(0,0,0,0.3)",
                              padding: 4,
                              borderRadius: 4,
                            }}
                          >
                            {f.compliant_snippet}
                          </pre>
                        )}
                        {approved && (f.rationale || f.tag) && (
                          <div style={{ color: "#34d399", fontSize: 10 }}>
                            Approved{f.tag ? ` [${f.tag}]` : ""}: {f.rationale}
                          </div>
                        )}
                        <div
                          style={{
                            display: "flex",
                            flexWrap: "wrap",
                            gap: 6,
                            alignItems: "center",
                            marginTop: 2,
                          }}
                        >
                          <button
                            type="button"
                            className="vibe-btn vibe-btn-sm"
                            onClick={() => copyPrompt(f)}
                          >
                            {isCopied(f.id) ? (
                              <Check size={11} aria-hidden="true" />
                            ) : (
                              <ClipboardCopy size={11} aria-hidden="true" />
                            )}{" "}
                            Copy Prompt
                          </button>
                          {!approved && !isComposing && (
                            <button
                              type="button"
                              className="vibe-btn vibe-btn-sm vibe-btn-primary"
                              onClick={() => setComposingId(f.id)}
                            >
                              Approve Finding
                            </button>
                          )}
                        </div>
                        {!approved && isComposing && (
                          <ApprovalComposer
                            compact
                            dispositionOptions={QUALITY_DISPOSITION_OPTIONS}
                            defaultDisposition="intentional"
                            dispositionLabel="Disposition tag"
                            rationaleLabel="Approval rationale"
                            rationalePlaceholder="Explain why this quality finding is approved..."
                            confirmLabel="Confirm Approval"
                            onCancel={() => setComposingId(null)}
                            onConfirm={({ rationale, tag }) =>
                              approve(f, rationale, tag || "intentional")
                            }
                          />
                        )}
                      </div>
                    )}
                  </div>
                )}
              </Disclosure>
            );
          })}
        </div>
      )}
    </div>
  );
};
