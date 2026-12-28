import { Radio } from "lucide-react";
import type React from "react";
import { useEffect, useRef, useState } from "react";
import { StatusRegion, ToggleButton } from "../../../components/ui";
import type { AgentFocusEvent } from "../types";

interface AgentRadarBadgeProps {
  followAgent: boolean;
  onToggleFollow: (enabled: boolean) => void;
  lastAgentEvent: AgentFocusEvent | null;
}

const AGENT_EVENT_THROTTLE_MS = 500;

export const AgentRadarBadge: React.FC<AgentRadarBadgeProps> = ({
  followAgent,
  onToggleFollow,
  lastAgentEvent,
}) => {
  const [displayedSummary, setDisplayedSummary] = useState<string | null>(
    followAgent && lastAgentEvent ? lastAgentEvent.summary : null
  );
  const lastUpdateRef = useRef<number>(0);
  const trailingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (trailingTimerRef.current !== null) {
      clearTimeout(trailingTimerRef.current);
      trailingTimerRef.current = null;
    }

    if (!followAgent || !lastAgentEvent) {
      setDisplayedSummary(null);
      return;
    }

    const summary = lastAgentEvent.summary;
    const now = Date.now();
    const elapsed = now - lastUpdateRef.current;

    if (elapsed >= AGENT_EVENT_THROTTLE_MS) {
      lastUpdateRef.current = now;
      setDisplayedSummary(summary);
    } else {
      trailingTimerRef.current = setTimeout(() => {
        trailingTimerRef.current = null;
        lastUpdateRef.current = Date.now();
        setDisplayedSummary(summary);
      }, AGENT_EVENT_THROTTLE_MS - elapsed);
    }

    return () => {
      if (trailingTimerRef.current !== null) {
        clearTimeout(trailingTimerRef.current);
        trailingTimerRef.current = null;
      }
    };
  }, [followAgent, lastAgentEvent]);

  return (
    <div
      style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8, maxWidth: "100%" }}
    >
      <ToggleButton
        pressed={followAgent}
        onClick={() => onToggleFollow(!followAgent)}
        className={`vibe-btn ${followAgent ? "vibe-btn-agent-active" : ""}`}
        title="Automatically focus and highlight symbols queried by AI Agents via MCP/CLI"
      >
        <Radio size={14} color={followAgent ? "#10b981" : "#94a3b8"} aria-hidden="true" />
        <span>Follow AI Agent</span>
      </ToggleButton>

      <StatusRegion
        as="span"
        politeness="polite"
        visuallyHidden={!displayedSummary}
        style={
          displayedSummary
            ? {
                fontSize: "0.6875rem",
                color: "#6ee7b7",
                background: "rgba(16, 185, 129, 0.1)",
                border: "1px solid rgba(16, 185, 129, 0.3)",
                padding: "0.25rem 0.5rem",
                minHeight: "var(--control-height)",
                display: "inline-flex",
                alignItems: "center",
                borderRadius: "var(--radius-md)",
                maxWidth: "min(220px, 100%)",
                overflowWrap: "anywhere",
              }
            : undefined
        }
        title={displayedSummary ?? undefined}
      >
        {displayedSummary ? `AI: ${displayedSummary}` : null}
      </StatusRegion>
    </div>
  );
};
