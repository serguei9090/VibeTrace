import axios from "axios";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  GitFork,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import {
  ApprovalComposer,
  Disclosure,
  ScrollRegion,
  useActionFeedback,
} from "../../../components/ui";
import {
  type ArchitecturalSplit,
  findMatchingSplit,
  getCachedSplitAudit,
  invalidateSplitAuditCache,
  type SplitAuditResponse,
  setCachedSplitAudit,
} from "../utils/inspectorAuditCache";

interface SplitAuditCardProps {
  apiUrl: string;
  symbolName: string;
  qualifiedName?: string | null;
  filePath?: string;
  onActiveCountChange?: (count: number) => void;
  onHasContentChange?: (hasContent: boolean) => void;
  onLoadedChange?: (loaded: boolean) => void;
}

export const SplitAuditCard: React.FC<SplitAuditCardProps> = ({
  apiUrl,
  symbolName,
  qualifiedName,
  filePath,
  onActiveCountChange,
  onHasContentChange,
  onLoadedChange,
}) => {
  const [split, setSplit] = useState<ArchitecturalSplit | null>(null);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [showPrompt, setShowPrompt] = useState(false);
  const { runAction } = useActionFeedback();

  useEffect(() => {
    setShowPrompt(false);
    if (!symbolName) {
      setSplit(null);
      setLoading(false);
      setLoaded(true);
      return;
    }

    const cached = getCachedSplitAudit(apiUrl, symbolName, filePath);
    if (cached) {
      setSplit(findMatchingSplit(cached, symbolName, qualifiedName));
      setLoading(false);
      setLoaded(true);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setLoaded(false);

    axios
      .get<SplitAuditResponse>(`${apiUrl}/api/splits/audit`, {
        params: { symbol: symbolName },
        signal: controller.signal,
      })
      .then((res) => {
        if (controller.signal.aborted) return;
        setCachedSplitAudit(apiUrl, symbolName, filePath, res.data);
        setSplit(findMatchingSplit(res.data, symbolName, qualifiedName));
      })
      .catch(() => {
        if (!controller.signal.aborted) setSplit(null);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
          setLoaded(true);
        }
      });

    return () => {
      controller.abort();
    };
  }, [apiUrl, symbolName, qualifiedName, filePath]);

  const handleApprove = async (nextRationale: string) => {
    if (!split) return;
    let actionErr: unknown;
    await runAction(
      async () => {
        await axios.post(`${apiUrl}/api/splits/approve`, {
          symbol: split.symbol,
          qualified_name: split.qualified_name,
          file_path: split.file_path || filePath || "",
          code_hash: split.code_hash,
          branches: split.branches.map((b) => b.target_name),
          status: "approved",
          rationale: nextRationale,
          reviewed_by: "developer",
        });

        invalidateSplitAuditCache(apiUrl, symbolName, filePath);
        if (split.file_path && split.file_path !== filePath) {
          invalidateSplitAuditCache(apiUrl, symbolName, split.file_path);
        }
        if (split.symbol !== symbolName) {
          invalidateSplitAuditCache(apiUrl, split.symbol, split.file_path || filePath);
        }

        setSplit({
          ...split,
          status: "APPROVED",
          baseline_hash: split.code_hash,
          rationale: nextRationale,
          reviewed_by: "developer",
          reviewed_at: new Date().toISOString(),
        });
        setShowPrompt(false);
      },
      {
        pending: `Saving split baseline for ${split.symbol}...`,
        success: `Approved split baseline for ${split.symbol}.`,
        error: (_err, msg) => `Failed to approve split baseline: ${msg}`,
        onError: (err) => {
          actionErr = err;
        },
      }
    );
    if (actionErr) {
      throw actionErr;
    }
  };

  const activeSplitCount = !loading && split && split.status !== "APPROVED" ? 1 : 0;

  useEffect(() => {
    onActiveCountChange?.(activeSplitCount);
  }, [activeSplitCount, onActiveCountChange]);

  useEffect(() => {
    onHasContentChange?.(!loading && Boolean(split));
  }, [loading, split, onHasContentChange]);

  useEffect(() => {
    onLoadedChange?.(loaded);
  }, [loaded, onLoadedChange]);

  if (loading || !split) return null;

  const isApproved = split.status === "APPROVED";
  const isModified = split.status === "MODIFIED_CODE";
  const isRisk = split.status === "RISK";

  let badgeBorder = "rgba(245, 158, 11, 0.35)";
  let badgeBg = "rgba(245, 158, 11, 0.12)";
  let badgeColor = "#fcd34d";
  let statusText = `Split: ${split.branches_count} Routes (Unreviewed)`;

  if (isApproved) {
    badgeBorder = "rgba(16, 185, 129, 0.35)";
    badgeBg = "rgba(16, 185, 129, 0.12)";
    badgeColor = "#6ee7b7";
    statusText = `Approved Split (${split.branches_count} Routes)`;
  } else if (isModified) {
    badgeBorder = "rgba(239, 68, 68, 0.4)";
    badgeBg = "rgba(239, 68, 68, 0.15)";
    badgeColor = "#fca5a5";
    statusText = "Split Modified (Hash Changed)";
  } else if (isRisk) {
    badgeBorder = "rgba(244, 63, 94, 0.45)";
    badgeBg = "rgba(244, 63, 94, 0.18)";
    badgeColor = "#fda4af";
    statusText = "Flagged Architectural Risk";
  }

  return (
    <Disclosure open={expanded} onOpenChange={setExpanded} closeOnEscape>
      {({ open, triggerProps, panelProps, containerProps }) => (
        <div
          {...containerProps}
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            padding: "8px 10px",
            borderRadius: 8,
            background: "rgba(15, 23, 42, 0.65)",
            border: `1px solid ${badgeBorder}`,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <button
              {...triggerProps}
              className="vibe-btn vibe-btn-sm"
              style={{
                background: badgeBg,
                borderColor: badgeBorder,
                color: badgeColor,
                fontWeight: 600,
              }}
            >
              {isApproved ? (
                <ShieldCheck size={14} aria-hidden="true" />
              ) : isModified ? (
                <AlertTriangle size={14} aria-hidden="true" />
              ) : isRisk ? (
                <ShieldAlert size={14} aria-hidden="true" />
              ) : (
                <GitFork size={14} aria-hidden="true" />
              )}
              <span>{statusText}</span>
              {open ? (
                <ChevronUp size={12} aria-hidden="true" />
              ) : (
                <ChevronDown size={12} aria-hidden="true" />
              )}
            </button>

            {!isApproved && !showPrompt && (
              <button
                type="button"
                className="vibe-btn vibe-btn-sm vibe-btn-primary"
                onClick={() => setShowPrompt(true)}
              >
                <Check size={12} aria-hidden="true" />
                <span>{isModified ? "Re-Approve" : "Approve Split"}</span>
              </button>
            )}
          </div>

          {showPrompt && (
            <ApprovalComposer
              compact
              header={
                <>
                  Approve SHA-256 baseline (<code>{split.code_hash.slice(0, 8)}</code>):
                </>
              }
              rationaleLabel="Review rationale"
              rationalePlaceholder="Review rationale..."
              confirmLabel="Confirm Baseline"
              onCancel={() => setShowPrompt(false)}
              onConfirm={({ rationale }) => handleApprove(rationale)}
            />
          )}

          {isApproved && split.rationale && (
            <div
              style={{
                fontSize: "10.5px",
                color: "#94a3b8",
                display: "flex",
                alignItems: "center",
                gap: 6,
              }}
            >
              <span>Rationale: {split.rationale}</span>
              <span style={{ color: "var(--text-muted)" }}>({split.code_hash.slice(0, 8)})</span>
            </div>
          )}

          {open && (
            <ScrollRegion
              {...panelProps}
              aria-label={`Dispatch targets for ${split.symbol}`}
              style={{
                maxHeight: "130px",
                overflowY: "auto",
                display: "flex",
                flexDirection: "column",
                gap: 4,
                padding: "6px",
                background: "rgba(0, 0, 0, 0.4)",
                borderRadius: 6,
                border: "1px solid rgba(255, 255, 255, 0.06)",
                fontSize: "10.5px",
              }}
            >
              <div
                style={{
                  color: "var(--text-dim)",
                  fontWeight: 600,
                  fontSize: "10px",
                  marginBottom: 2,
                }}
              >
                DISPATCH TARGETS ({split.branches.length})
              </div>
              {split.branches.map((b) => (
                <div
                  key={`${b.target_file}:${b.target_name}:${b.call_line ?? 0}`}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    borderLeft: "2px solid #6366f1",
                    paddingLeft: 6,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      color: "#cbd5e1",
                    }}
                  >
                    <span>{b.target_name}</span>
                    <span style={{ color: "#818cf8" }}>{b.relation_type}</span>
                  </div>
                  <span style={{ color: "var(--text-muted)", fontSize: "9.5px" }}>
                    {b.target_file}
                    {b.call_line ? `:L${b.call_line}` : ""}
                  </span>
                </div>
              ))}
            </ScrollRegion>
          )}
        </div>
      )}
    </Disclosure>
  );
};
