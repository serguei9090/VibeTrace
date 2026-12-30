import axios from "axios";
import { ChevronDown, ChevronUp, ShieldAlert, ShieldCheck } from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import { Disclosure, ScrollRegion, StatusRegion } from "../../../components/ui";
import {
  type CallerGuardResponse,
  getCachedCallerGuard,
  setCachedCallerGuard,
} from "../utils/inspectorAuditCache";

interface CallerGuardBadgeProps {
  apiUrl: string;
  symbolName: string;
  filePath?: string;
}

export const CallerGuardBadge: React.FC<CallerGuardBadgeProps> = ({
  apiUrl,
  symbolName,
  filePath,
}) => {
  const [report, setReport] = useState<CallerGuardResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    if (!symbolName) {
      setReport(null);
      setLoading(false);
      return;
    }

    const cached = getCachedCallerGuard(apiUrl, symbolName, filePath);
    if (cached) {
      setReport(cached);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    setLoading(true);

    axios
      .get<CallerGuardResponse>(`${apiUrl}/api/vibe/guard`, {
        params: {
          symbol: symbolName,
          file_path: filePath,
        },
        signal: controller.signal,
      })
      .then((res) => {
        if (controller.signal.aborted) return;
        setCachedCallerGuard(apiUrl, symbolName, filePath, res.data);
        setReport(res.data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setReport(null);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [apiUrl, symbolName, filePath]);

  const isSafe = report ? report.total_callers === 0 : false;

  return (
    <>
      <StatusRegion
        politeness="polite"
        visuallyHidden={!loading}
        style={
          loading
            ? {
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontSize: "11px",
                color: "var(--text-dim)",
                padding: "4px 8px",
                borderRadius: 6,
                background: "rgba(255, 255, 255, 0.04)",
              }
            : undefined
        }
      >
        {loading && (
          <>
            <ShieldCheck size={13} className="spin" aria-hidden="true" />
            <span>Checking caller guard...</span>
          </>
        )}
      </StatusRegion>

      {!loading &&
        report?.found &&
        (isSafe ? (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "5px 9px",
              borderRadius: 6,
              border: "1px solid rgba(16, 185, 129, 0.35)",
              background: "rgba(16, 185, 129, 0.12)",
              color: "#6ee7b7",
              fontSize: "11px",
              fontWeight: 600,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <ShieldCheck size={14} aria-hidden="true" />
              <span>Caller Guard: 0 Callers (Safe)</span>
            </div>
          </div>
        ) : (
          <Disclosure open={expanded} onOpenChange={setExpanded} closeOnEscape>
            {({ open, triggerProps, panelProps, containerProps }) => (
              <div {...containerProps} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <button
                  {...triggerProps}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "5px 9px",
                    borderRadius: 6,
                    cursor: "pointer",
                    border: "1px solid rgba(244, 63, 94, 0.35)",
                    background: "rgba(244, 63, 94, 0.12)",
                    color: "#fda4af",
                    fontSize: "11px",
                    fontWeight: 600,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <ShieldAlert size={14} aria-hidden="true" />
                    <span>{`Caller Guard: ${report.total_callers} Callers`}</span>
                  </div>
                  {open ? (
                    <ChevronUp size={13} aria-hidden="true" />
                  ) : (
                    <ChevronDown size={13} aria-hidden="true" />
                  )}
                </button>

                {open && (
                  <ScrollRegion
                    {...panelProps}
                    aria-label={`Caller sites for ${symbolName}`}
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
                    {report.callers.length > 0 ? (
                      report.callers.map((c) => (
                        <div
                          key={`${c.caller_file}:${c.caller_name}:${c.call_line ?? 0}`}
                          style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: 2,
                            padding: "3px 5px",
                            borderBottom: "1px solid rgba(255, 255, 255, 0.04)",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <span style={{ fontWeight: 600, color: "var(--text-main)" }}>
                              {c.caller_name}
                            </span>
                            <span style={{ color: "var(--text-dim)", fontSize: "10px" }}>
                              {c.caller_file}:{c.call_line || "?"}
                            </span>
                          </div>
                          {c.call_snippet && (
                            <div
                              style={{
                                color: "#94a3b8",
                                fontFamily: "monospace",
                                fontSize: "10px",
                                whiteSpace: "nowrap",
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                              }}
                            >
                              {c.call_snippet}
                            </div>
                          )}
                        </div>
                      ))
                    ) : (
                      <div style={{ color: "var(--text-dim)", padding: "2px 4px" }}>
                        No caller site details available.
                      </div>
                    )}
                  </ScrollRegion>
                )}
              </div>
            )}
          </Disclosure>
        ))}
    </>
  );
};
