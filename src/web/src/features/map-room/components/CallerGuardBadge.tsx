import axios from "axios";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import { StatusRegion } from "../../../components/ui";

interface CallerSite {
  caller_name: string;
  caller_file: string;
  call_line?: number;
  call_snippet?: string;
}

interface CallerGuardResponse {
  found: boolean;
  symbol: string;
  file_path?: string;
  total_callers: number;
  callers: CallerSite[];
  safety_advisory: string;
}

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

  useEffect(() => {
    if (!symbolName) return;

    let cancelled = false;
    setLoading(true);

    axios
      .get<CallerGuardResponse>(`${apiUrl}/api/vibe/guard`, {
        params: {
          symbol: symbolName,
          file_path: filePath,
        },
      })
      .then((res) => {
        if (!cancelled) setReport(res.data);
      })
      .catch(() => {
        if (!cancelled) setReport(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [apiUrl, symbolName, filePath]);

  const isSafe = report ? report.total_callers === 0 : false;
  const callerLabel =
    report && report.total_callers === 1 ? "1 Caller" : `${report?.total_callers ?? 0} Callers`;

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
              gap: 6,
              padding: "5px 9px",
              borderRadius: 6,
              border: "1px solid rgba(16, 185, 129, 0.35)",
              background: "rgba(16, 185, 129, 0.12)",
              color: "#6ee7b7",
              fontSize: "11px",
              fontWeight: 600,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
              <ShieldCheck size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
              <span>Caller Guard: 0 Callers (Safe)</span>
            </div>
          </div>
        ) : (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 3,
              padding: "6px 9px",
              borderRadius: 6,
              border: "1px solid rgba(244, 63, 94, 0.35)",
              background: "rgba(244, 63, 94, 0.12)",
              color: "#fda4af",
              fontSize: "11px",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
              <ShieldAlert size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
              <span>{`Caller Guard: ${callerLabel}`}</span>
            </div>
            {report.safety_advisory && (
              <div style={{ fontSize: "10.5px", color: "#fecdd3", lineHeight: 1.35 }}>
                {report.safety_advisory}
              </div>
            )}
          </div>
        ))}
    </>
  );
};
