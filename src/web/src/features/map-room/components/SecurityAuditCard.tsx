import axios from "axios";
import {
  Check,
  ChevronDown,
  ChevronUp,
  ClipboardCopy,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import { Disclosure, useActionFeedback } from "../../../components/ui";
import { MAP_ROOM_COPY } from "../../../lib/uiCopy";
import type { SecurityAuditReportUI, SecurityFindingUI } from "../types";

interface SecurityAuditCardProps {
  apiUrl: string;
  filePath?: string;
  startLine?: number;
  endLine?: number;
  onShowPath?: (from: string, to: string) => void;
}

const SEVERITY_COLOR: Record<string, string> = {
  CRITICAL: "#ef4444",
  HIGH: "#f97316",
  MEDIUM: "#eab308",
  LOW: "#60a5fa",
  INFO: "#94a3b8",
};

const buildFixPrompt = (f: SecurityFindingUI): string =>
  [
    `Fix security finding ${f.cwe_id} (${f.severity}) "${f.title}" in ${f.file_path}:${f.start_line}-${f.end_line}.`,
    f.message,
    f.remediation_guidance ? `Guidance: ${f.remediation_guidance}` : "",
    f.compliant_snippet ? `Compliant example:\n${f.compliant_snippet}` : "",
  ]
    .filter(Boolean)
    .join("\n\n");

export const SecurityAuditCard: React.FC<SecurityAuditCardProps> = ({
  apiUrl,
  filePath,
  startLine,
  endLine,
  onShowPath,
}) => {
  const [findings, setFindings] = useState<SecurityFindingUI[]>([]);
  const [openId, setOpenId] = useState<string | null>(null);
  const [rationale, setRationale] = useState("Security review verified");
  const [tag, setTag] = useState("risk-accepted");
  const [busyId, setBusyId] = useState<string | null>(null);
  const { runAction, copyText, isCopied } = useActionFeedback();

  useEffect(() => {
    if (!filePath || filePath === "external") {
      setFindings([]);
      return;
    }
    let cancelled = false;
    axios
      .get<SecurityAuditReportUI>(`${apiUrl}/api/security/audit`, {
        params: { file_path: filePath, skip_deps: true },
      })
      .then((res) => {
        if (cancelled) return;
        const inRange = res.data.findings.filter(
          (f) =>
            startLine == null ||
            endLine == null ||
            (f.start_line <= endLine && f.end_line >= startLine)
        );
        setFindings(inRange);
      })
      .catch(() => {
        if (!cancelled) setFindings([]);
      });
    return () => {
      cancelled = true;
    };
  }, [apiUrl, filePath, startLine, endLine]);

  const approve = async (f: SecurityFindingUI) => {
    setBusyId(f.id);
    try {
      await runAction(
        async () => {
          await axios.post(`${apiUrl}/api/security/approve`, {
            finding_id: f.id,
            rule_id: f.rule_id,
            file_path: f.file_path,
            code_hash: f.code_hash,
            severity: f.severity,
            rationale: rationale || "Security review verified",
            status: "APPROVED",
            tag,
            reviewed_by: "developer",
          });
          setFindings((prev) =>
            prev.map((x) => (x.id === f.id ? { ...x, status: "APPROVED", tag, rationale } : x))
          );
        },
        {
          pending: `Approving security exception for ${f.cwe_id}...`,
          success: `Approved security exception for ${f.cwe_id}.`,
          error: (_err, msg) => `Failed to approve security exception: ${msg}`,
        }
      );
    } finally {
      setBusyId(null);
    }
  };

  const copyPrompt = async (f: SecurityFindingUI) => {
    await copyText(buildFixPrompt(f), {
      key: f.id,
      successMessage: `Copied fix prompt for ${f.cwe_id}.`,
      errorMessage: "Failed to copy fix prompt to clipboard.",
      resetDelayMs: 1500,
    });
  };

  if (findings.length === 0) return null;

  return (
    <div
      style={{
        border: "1px solid rgba(239, 68, 68, 0.35)",
        background: "rgba(15, 23, 42, 0.75)",
        borderRadius: 8,
        padding: 8,
        display: "flex",
        flexDirection: "column",
        gap: 6,
      }}
    >
      {findings.map((f) => {
        const open = openId === f.id;
        const approved = f.status === "APPROVED";
        const color = SEVERITY_COLOR[f.severity] ?? "#94a3b8";
        return (
          <Disclosure
            key={f.id}
            open={open}
            onOpenChange={(next) => setOpenId(next ? f.id : null)}
            closeOnEscape
          >
            {({ triggerProps, panelProps, containerProps }) => (
              <div {...containerProps} style={{ fontSize: 11, color: "#e2e8f0" }}>
                <button {...triggerProps} className="vibe-disclosure-trigger">
                  {approved ? (
                    <ShieldCheck size={13} color="#34d399" />
                  ) : (
                    <ShieldAlert size={13} color={color} />
                  )}
                  <span style={{ color, fontWeight: 700 }}>{f.severity}</span>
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
                    {f.category.replace("_", " ")}
                  </span>
                  <span style={{ flex: 1 }}>
                    {f.cwe_id} · {f.title} (L{f.start_line})
                  </span>
                  {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {open && (
                  <div
                    {...panelProps}
                    style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}
                  >
                    <div>{f.message}</div>
                    {f.metadata?.taint_path && (
                      <div style={{ color: "#fdba74" }}>
                        Reachable from untrusted input: {f.metadata.taint_path.join(" → ")}
                        {onShowPath && (
                          <button
                            type="button"
                            style={{ marginLeft: 8 }}
                            onClick={() =>
                              onShowPath(
                                f.metadata?.taint_path?.[0] ?? "",
                                f.metadata?.taint_path?.at(-1) ?? ""
                              )
                            }
                          >
                            Show path
                          </button>
                        )}
                      </div>
                    )}
                    {f.metadata?.tainted_variables &&
                      Object.keys(f.metadata.tainted_variables).length > 0 && (
                        <div style={{ fontSize: 10.5, color: "#cbd5e1" }}>
                          {MAP_ROOM_COPY.untrustedDataVariables}:{" "}
                          {Object.entries(f.metadata.tainted_variables)
                            .map(([fn, vars]) => `${fn}(${vars.join(", ")})`)
                            .join(" → ")}
                        </div>
                      )}
                    {f.remediation_guidance && <div>{f.remediation_guidance}</div>}
                    {f.non_compliant_snippet && (
                      <pre style={{ margin: 0, color: "#fca5a5", whiteSpace: "pre-wrap" }}>
                        {f.non_compliant_snippet}
                      </pre>
                    )}
                    {f.compliant_snippet && (
                      <pre style={{ margin: 0, color: "#6ee7b7", whiteSpace: "pre-wrap" }}>
                        {f.compliant_snippet}
                      </pre>
                    )}
                    {approved && (f.rationale || f.tag) && (
                      <div style={{ color: "#34d399" }}>
                        Approved{f.tag ? ` [${f.tag}]` : ""}: {f.rationale}
                      </div>
                    )}
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      <button type="button" onClick={() => copyPrompt(f)}>
                        {isCopied(f.id) ? (
                          <Check size={11} aria-hidden="true" />
                        ) : (
                          <ClipboardCopy size={11} aria-hidden="true" />
                        )}{" "}
                        Copy AI fix prompt
                      </button>
                      {!approved && (
                        <>
                          <select
                            aria-label="Disposition tag"
                            value={tag}
                            onChange={(e) => setTag(e.target.value)}
                            style={{ fontSize: 11 }}
                          >
                            <option value="risk-accepted">risk-accepted</option>
                            <option value="no-alternative">no-alternative</option>
                            <option value="false-positive">false-positive</option>
                            <option value="compensating-control">compensating-control</option>
                          </select>
                          <input
                            aria-label="Approval rationale"
                            value={rationale}
                            onChange={(e) => setRationale(e.target.value)}
                            style={{ flex: 1, fontSize: 11 }}
                          />
                          <button
                            type="button"
                            disabled={busyId === f.id}
                            onClick={() => approve(f)}
                          >
                            Approve exception
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </Disclosure>
        );
      })}
    </div>
  );
};
