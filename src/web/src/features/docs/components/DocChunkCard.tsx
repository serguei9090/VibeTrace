import { ChevronDown, ChevronUp, FileText, Layers } from "lucide-react";
import type React from "react";
import { useState } from "react";
import { Disclosure, IconButton } from "../../../components/ui";
import { DOCS_COPY, getRelevanceBadge, type RelevanceTier } from "../../../lib/uiCopy";
import type { DocChunk } from "../types";

interface DocChunkCardProps {
  chunk: DocChunk;
  allScores?: readonly number[];
}

const RELEVANCE_BADGE_STYLES: Record<
  RelevanceTier,
  { background: string; color: string; border: string }
> = {
  high: {
    background: "rgba(16, 185, 129, 0.15)",
    color: "#6ee7b7",
    border: "1px solid rgba(16, 185, 129, 0.3)",
  },
  good: {
    background: "rgba(99, 102, 241, 0.15)",
    color: "#a5b4fc",
    border: "1px solid rgba(99, 102, 241, 0.3)",
  },
  related: {
    background: "rgba(148, 163, 184, 0.14)",
    color: "#cbd5e1",
    border: "1px solid rgba(148, 163, 184, 0.28)",
  },
};

export const DocChunkCard: React.FC<DocChunkCardProps> = ({ chunk, allScores }) => {
  const [expanded, setExpanded] = useState(false);
  const isGlobal = chunk.scope === "global";
  const docLabel = chunk?.file_path || DOCS_COPY.docFallbackLabel;
  const relevance = getRelevanceBadge(chunk.score, allScores ?? [chunk.score]);
  const relevanceStyle = RELEVANCE_BADGE_STYLES[relevance.tier];

  return (
    <Disclosure open={expanded} onOpenChange={setExpanded} closeOnEscape>
      {({ open, toggle, panelId, triggerRef, panelProps, containerProps }) => (
        <div
          {...containerProps}
          style={{
            background: "rgba(20, 24, 38, 0.75)",
            border: "1px solid rgba(255, 255, 255, 0.08)",
            borderRadius: "8px",
            padding: "12px 14px",
            display: "flex",
            flexDirection: "column",
            gap: "8px",
            transition: "border-color 0.2s ease",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "8px",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
              <span
                style={{
                  fontSize: "10px",
                  fontWeight: 700,
                  padding: "2px 6px",
                  borderRadius: "4px",
                  letterSpacing: "0.05em",
                  background: isGlobal ? "rgba(168, 85, 247, 0.2)" : "rgba(16, 185, 129, 0.2)",
                  color: isGlobal ? "#c084fc" : "#34d399",
                  border: `1px solid ${isGlobal ? "rgba(168, 85, 247, 0.4)" : "rgba(16, 185, 129, 0.4)"}`,
                }}
              >
                {DOCS_COPY.scopeLabels[chunk.scope]}
              </span>
              <span
                style={{
                  fontSize: "11px",
                  fontWeight: 600,
                  color: "var(--text-dim)",
                  background: "rgba(255, 255, 255, 0.06)",
                  padding: "2px 6px",
                  borderRadius: "4px",
                }}
              >
                {chunk.catalog}
              </span>
              <span
                style={{
                  fontSize: "11px",
                  fontWeight: 600,
                  padding: "2px 8px",
                  borderRadius: "9999px",
                  ...relevanceStyle,
                }}
              >
                {relevance.label}
              </span>
            </div>

            <IconButton
              ref={triggerRef}
              label={open ? `Collapse ${docLabel}` : `Expand ${docLabel}`}
              expanded={open}
              controls={panelId}
              onClick={toggle}
              icon={open ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
              style={{
                minWidth: "var(--target-min-size)",
                minHeight: "var(--target-min-size)",
                background: "transparent",
                border: "none",
                color: "var(--text-dim)",
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                padding: "4px",
              }}
            />
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: "6px",
              fontSize: "0.75rem",
              color: "#93c5fd",
              minWidth: 0,
              overflowWrap: "anywhere",
            }}
          >
            <FileText size={14} color="#60a5fa" aria-hidden="true" style={{ flexShrink: 0 }} />
            <span style={{ fontWeight: 600 }}>{chunk?.file_path || "Unknown document"}</span>
            <span style={{ color: "var(--text-muted)" }}>
              (L{chunk?.start_line ?? 0}-L{chunk?.end_line ?? 0})
            </span>
          </div>

          {chunk.heading_path && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "6px",
                fontSize: "0.6875rem",
                color: "#a5b4fc",
                minWidth: 0,
                overflowWrap: "anywhere",
              }}
            >
              <Layers size={13} color="#818cf8" aria-hidden="true" style={{ flexShrink: 0 }} />
              <span style={{ fontStyle: "italic" }}>{chunk.heading_path}</span>
            </div>
          )}

          <section
            {...panelProps}
            aria-label={`Content for ${docLabel}`}
            // biome-ignore lint/a11y/noNoninteractiveTabindex: scrollable documentation excerpt requires keyboard focus access (WCAG 2.1.1)
            tabIndex={0}
            style={{
              fontSize: "12px",
              color: "var(--text-dim)",
              lineHeight: "1.5",
              background: "rgba(10, 12, 20, 0.6)",
              padding: "8px 10px",
              borderRadius: "6px",
              border: "1px solid rgba(255, 255, 255, 0.04)",
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
              fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
              maxHeight: open ? "400px" : "100px",
              overflowY: "auto",
            }}
          >
            {open
              ? chunk.content
              : `${chunk.content.slice(0, 260)}${chunk.content.length > 260 ? "..." : ""}`}
          </section>
        </div>
      )}
    </Disclosure>
  );
};
