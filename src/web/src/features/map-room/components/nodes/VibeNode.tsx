import { Handle, Position } from "@xyflow/react";
import { ArrowDownRight, ArrowUpRight, Code2, Globe, Lock } from "lucide-react";
import type React from "react";
import { memo } from "react";
import { Disclosure, getSymbolKindMeta, ScrollRegion } from "../../../../components/ui";
import type { VibeNodeData } from "../../types";

export const VibeNode = memo(({ id, data }: { id?: string; data: VibeNodeData }) => {
  const nodeId = id || (data.id as string);
  const symbolName = String(data.qualified_name || data.label);
  const isHighlighted = data.isHighlighted;
  const isDimmed = data.isDimmed;
  const isPrivate = data.visibility === "private";
  const isTraceMode = data.layoutMode === "trace";
  const decorators =
    typeof data.decorators === "string"
      ? data.decorators.split(",").filter(Boolean)
      : Array.isArray(data.decorators)
        ? data.decorators
        : [];

  const kindTheme = getSymbolKindMeta(data.kind);
  let accentColor = kindTheme.accent;
  let glowColor = kindTheme.glow;

  if (data.isImpact) {
    accentColor = "#f87171"; // red-400
    glowColor = "rgba(248, 113, 113, 0.4)";
  }

  const bgGradient = isDimmed
    ? "var(--node-dimmed-bg, #11131d)"
    : isHighlighted
      ? "linear-gradient(135deg, rgba(35, 39, 64, 0.98) 0%, rgba(22, 25, 42, 0.98) 100%)"
      : "linear-gradient(135deg, rgba(23, 26, 40, 0.95) 0%, rgba(14, 16, 26, 0.95) 100%)";

  const borderSideColor = isDimmed
    ? "var(--node-dimmed-border, #475569)"
    : isHighlighted
      ? accentColor
      : "rgba(255, 255, 255, 0.08)";
  const borderStyle = isDimmed ? "dashed" : "solid";

  const cardStyle: React.CSSProperties = {
    background: bgGradient,
    borderLeft: isDimmed
      ? "4px solid var(--node-dimmed-border, #475569)"
      : `4px solid ${accentColor}`,
    borderTop: `1px ${borderStyle} ${borderSideColor}`,
    borderRight: `1px ${borderStyle} ${borderSideColor}`,
    borderBottom: `1px ${borderStyle} ${borderSideColor}`,
    boxShadow: isDimmed
      ? "none"
      : isHighlighted
        ? `0 0 24px ${glowColor}, 0 8px 32px rgba(0, 0, 0, 0.6), inset 0 1px 0 rgba(255, 255, 255, 0.15)`
        : "0 4px 16px -2px rgba(0, 0, 0, 0.5), inset 0 1px 0 rgba(255, 255, 255, 0.06)",
    transition: "background 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease",
  };

  return (
    <div
      className={isDimmed ? "vibe-node is-dimmed" : "vibe-node"}
      data-dimmed={isDimmed ? "true" : undefined}
      style={cardStyle}
    >
      <Handle
        type="target"
        position={isTraceMode ? Position.Left : Position.Top}
        style={{
          background: isDimmed ? "var(--node-dimmed-border, #475569)" : accentColor,
          width: 8,
          height: 8,
          border: "2px solid #090a10",
        }}
      />
      <div className="node-header">
        <div
          className="node-type"
          style={{ color: isDimmed ? "var(--node-dimmed-subtext, #94a3b8)" : accentColor }}
        >
          {isPrivate ? (
            <Lock size={11} aria-hidden="true" style={{ marginRight: 4 }} />
          ) : (
            <Globe size={11} aria-hidden="true" style={{ marginRight: 4 }} />
          )}
          {data.kind}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
          {data.stepBadge && <span className="vibe-badge vibe-badge-step">{data.stepBadge}</span>}
          {data.splitBadge && (
            <Disclosure portal closeOnEscape>
              {({ triggerProps, panelProps, containerProps, renderPanel }) => (
                <div {...containerProps} style={{ display: "inline-flex" }}>
                  <button
                    {...triggerProps}
                    className="nodrag nopan vibe-node-split-btn"
                    aria-label={`${data.splitBadge} branching paths for ${symbolName}`}
                    onPointerDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation();
                      triggerProps.onClick();
                    }}
                  >
                    <span aria-hidden="true">⑂</span> {data.splitBadge}
                  </button>
                  {renderPanel(
                    <div {...panelProps} className="vibe-metadata-popover">
                      <div className="vibe-metadata-popover-title">
                        Branching Point ({data.splitBadge} paths)
                      </div>
                      {data.splitBranches && data.splitBranches.length > 0 ? (
                        <ScrollRegion
                          aria-label={`Branching paths for ${symbolName}`}
                          style={{ maxHeight: 180, overflowY: "auto" }}
                        >
                          <ul className="vibe-metadata-popover-list">
                            {(data.splitBranches as string[]).map((branch) => (
                              <li key={branch}>{branch}</li>
                            ))}
                          </ul>
                        </ScrollRegion>
                      ) : (
                        <div style={{ color: "var(--text-dim)" }}>
                          Splits into {data.splitBadge} calls
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </Disclosure>
          )}
          {data.securityBadge && (
            <span
              className={`vibe-badge vibe-badge-security ${
                data.securityBadge === "CRITICAL"
                  ? "vibe-badge-critical"
                  : data.securityBadge === "HIGH"
                    ? "vibe-badge-high"
                    : "vibe-badge-medium"
              }`}
              title={`Security Finding: ${data.securityBadge}`}
            >
              🛡️ {data.securityBadge}
            </span>
          )}
          {data.impactBadge && (
            <span
              className={`vibe-badge ${
                data.impactBadge === "TARGET" ? "vibe-badge-target" : "vibe-badge-impacted"
              }`}
            >
              {data.impactBadge}
            </span>
          )}
          {decorators.length > 0 && (
            <div className="node-decorators">
              {decorators.map((d: string) =>
                d.length > 10 ? (
                  <Disclosure key={d} portal closeOnEscape>
                    {({ triggerProps, panelProps, containerProps, renderPanel }) => (
                      <div {...containerProps} style={{ display: "inline-flex" }}>
                        <button
                          {...triggerProps}
                          className="nodrag nopan decorator-badge decorator-badge-btn"
                          aria-label={`@${d.substring(0, 10)}.. — show full decorator`}
                          onPointerDown={(e) => e.stopPropagation()}
                          onClick={(e) => {
                            e.stopPropagation();
                            triggerProps.onClick();
                          }}
                        >
                          @{d.substring(0, 10)}..
                        </button>
                        {renderPanel(
                          <div {...panelProps} className="vibe-metadata-popover">
                            <div className="vibe-metadata-popover-title">Full Decorator</div>
                            <pre className="vibe-metadata-popover-code">@{d}</pre>
                          </div>
                        )}
                      </div>
                    )}
                  </Disclosure>
                ) : (
                  <span key={d} className="decorator-badge">
                    @{d}
                  </span>
                )
              )}
            </div>
          )}
        </div>
      </div>
      <div
        className="node-name"
        style={{ color: isDimmed ? "var(--node-dimmed-text, #cbd5e1)" : "#f8fafc" }}
        title={String(data.qualified_name || data.label)}
      >
        {data.qualified_name || data.label}
      </div>
      {data.signature &&
        (data.signature.length > 36 ? (
          <div className="vibe-node-sig-row">
            <span
              className="vibe-node-sig-text"
              style={{
                color: isDimmed ? "var(--node-dimmed-subtext, #94a3b8)" : "#94a3b8",
              }}
            >
              {data.signature.substring(0, 36)}
            </span>
            <Disclosure portal closeOnEscape>
              {({ triggerProps, panelProps, containerProps, renderPanel }) => (
                <div {...containerProps} style={{ display: "inline-flex", flexShrink: 0 }}>
                  <button
                    {...triggerProps}
                    className="nodrag nopan vibe-node-sig-btn"
                    style={{
                      color: isDimmed ? "var(--node-dimmed-subtext, #94a3b8)" : "#cbd5e1",
                    }}
                    aria-label={`${data.signature!.substring(0, 36)}... — show full signature`}
                    onPointerDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation();
                      triggerProps.onClick();
                    }}
                  >
                    ...
                  </button>
                  {renderPanel(
                    <div {...panelProps} className="vibe-metadata-popover">
                      <div className="vibe-metadata-popover-title">Full Signature</div>
                      <pre className="vibe-metadata-popover-code">{data.signature}</pre>
                    </div>
                  )}
                </div>
              )}
            </Disclosure>
          </div>
        ) : (
          <div
            style={{
              marginTop: 6,
              fontSize: "10px",
              color: isDimmed ? "var(--node-dimmed-subtext, #94a3b8)" : "#94a3b8",
              fontFamily: "JetBrains Mono, monospace",
              background: "rgba(0, 0, 0, 0.25)",
              padding: "3px 6px",
              borderRadius: "4px",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {data.signature}
          </div>
        ))}

      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: "5px",
          marginTop: "8px",
          flexWrap: "wrap",
        }}
      >
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            if (nodeId && data.onSelectNode) {
              data.onSelectNode(nodeId);
            }
          }}
          className="nodrag nopan node-inspect-btn"
          aria-label={`Inspect ${symbolName} (${data.kind})`}
        >
          <Code2 size={10} aria-hidden="true" /> Inspect
        </button>
        {data.unrevealedCallers !== undefined && data.unrevealedCallers > 0 && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              if (nodeId && data.onExpandCallers) data.onExpandCallers(nodeId);
            }}
            className="nodrag nopan node-expand-pill"
            aria-label={`Reveal ${data.unrevealedCallers} upstream ${data.unrevealedCallers === 1 ? "caller" : "callers"} for ${symbolName}`}
            title={`Reveal ${data.unrevealedCallers} upstream callers`}
          >
            <ArrowUpRight size={10} aria-hidden="true" /> +{data.unrevealedCallers} callers
          </button>
        )}
        {data.unrevealedCallees !== undefined && data.unrevealedCallees > 0 && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              if (nodeId && data.onExpandCallees) data.onExpandCallees(nodeId);
            }}
            className="nodrag nopan node-expand-pill node-expand-callees"
            aria-label={`Reveal ${data.unrevealedCallees} downstream ${data.unrevealedCallees === 1 ? "callee" : "callees"} for ${symbolName}`}
            title={`Reveal ${data.unrevealedCallees} downstream callees`}
          >
            <ArrowDownRight size={10} aria-hidden="true" /> +{data.unrevealedCallees} callees
          </button>
        )}
      </div>

      <Handle
        type="source"
        position={isTraceMode ? Position.Right : Position.Bottom}
        style={{
          background: isDimmed ? "var(--node-dimmed-border, #475569)" : accentColor,
          width: 8,
          height: 8,
          border: "2px solid #090a10",
        }}
      />
    </div>
  );
});

VibeNode.displayName = "VibeNode";
