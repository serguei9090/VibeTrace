import { Panel } from "@xyflow/react";
import axios from "axios";
import { ArrowDownRight, ArrowUpRight, Code2, FileCode, Network, X } from "lucide-react";
import type React from "react";
import { useEffect, useId, useMemo, useState } from "react";
import { DrawerPanel, StatusRegion } from "../../../components/ui";
import { useOptionalMapRoomLayout } from "../hooks/useMapRoomLayout";
import type { NodeNeighborsResponse, RawGraphEdge, RawGraphNode, SelectedElement } from "../types";
import { getEdgeId } from "../utils/graphTraversal";
import { CallerGuardBadge } from "./CallerGuardBadge";
import { QualityAuditCard } from "./QualityAuditCard";
import { SecurityAuditCard } from "./SecurityAuditCard";
import { SplitAuditCard } from "./SplitAuditCard";
import { VibeBundleButton } from "./VibeBundleButton";

interface CodeInspectorDrawerProps {
  apiUrl: string;
  selectedElement: SelectedElement | null;
  rawNodes: RawGraphNode[];
  rawEdges: RawGraphEdge[];
  revealedNodeIds?: Set<string>;
  onClose: () => void;
  onFocusNode?: (nodeId: string) => void;
  onSelectEdge?: (edgeId: string) => void;
  onExpandCallees?: (nodeId: string) => void;
  onExpandCallers?: (nodeId: string) => void;
  onExpandNodeConnections?: (nodeId: string) => void;
  onShowTracePath?: (from: string, to: string) => void;
  fallbackFocusRef?: React.RefObject<HTMLElement | null>;
}

interface SourceResponse {
  file_path: string;
  start_line: number;
  end_line: number;
  source_code: string;
}

const INITIAL_CALLERS_LIMIT = 5;
const INITIAL_CALLEES_LIMIT = 6;

export const CodeInspectorDrawer: React.FC<CodeInspectorDrawerProps> = ({
  apiUrl,
  selectedElement,
  rawNodes,
  rawEdges,
  revealedNodeIds,
  onClose,
  onFocusNode,
  onSelectEdge,
  onExpandCallees,
  onExpandCallers,
  onExpandNodeConnections,
  onShowTracePath,
  fallbackFocusRef,
}) => {
  const layout = useOptionalMapRoomLayout();
  const isRightRailDocked = layout ? layout.canDockRightRail && layout.isFilterOpen : false;
  const [sourceData, setSourceData] = useState<SourceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [errText, setErrText] = useState<string | null>(null);
  const [nodeDetails, setNodeDetails] = useState<NodeNeighborsResponse | null>(null);
  const [expandedCallersNodeId, setExpandedCallersNodeId] = useState<string | null>(null);
  const [expandedCalleesNodeId, setExpandedCalleesNodeId] = useState<string | null>(null);
  const connectionsHeadingId = useId();

  const selectedNode =
    selectedElement?.type === "node"
      ? rawNodes.find((n) => n.id === selectedElement.id) || null
      : null;

  const selectedEdge =
    selectedElement?.type === "edge"
      ? rawEdges.find(
          (e) => getEdgeId(e.from_node_id, e.to_node_id, e.relation_type) === selectedElement.id
        ) || null
      : null;

  const callerNode = selectedEdge
    ? rawNodes.find((n) => n.id === selectedEdge.from_node_id) || null
    : null;
  const calleeNode = selectedEdge
    ? rawNodes.find((n) => n.id === selectedEdge.to_node_id) || null
    : null;

  const targetNode = selectedNode || callerNode;
  const highlightCallLine = selectedEdge?.call_line || null;

  // Fetch full symbol metadata (including docstring) and 1-hop neighbors on demand
  useEffect(() => {
    if (!targetNode?.id) {
      setNodeDetails(null);
      return;
    }

    let cancelled = false;
    axios
      .get<NodeNeighborsResponse>(
        `${apiUrl}/api/node/${encodeURIComponent(targetNode.id)}/neighbors`,
        { params: { direction: "both" } }
      )
      .then((res) => {
        if (!cancelled && res.data?.center_node) {
          setNodeDetails(res.data);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setNodeDetails(null);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [apiUrl, targetNode?.id]);

  const effectiveDocstring =
    (nodeDetails?.center_node?.id === targetNode?.id
      ? nodeDetails?.center_node?.docstring
      : undefined) ?? targetNode?.docstring;

  const rawNodesMap = useMemo(() => {
    const map = new Map(rawNodes.map((n) => [n.id, n]));
    if (nodeDetails && nodeDetails.center_node?.id === targetNode?.id) {
      for (const n of nodeDetails.nodes || []) {
        if (!map.has(n.id)) map.set(n.id, n);
      }
    }
    return map;
  }, [rawNodes, nodeDetails, targetNode?.id]);

  const effectiveEdges = useMemo(() => {
    if (!targetNode) return rawEdges;
    if (
      !nodeDetails ||
      nodeDetails.center_node?.id !== targetNode.id ||
      !nodeDetails.edges?.length
    ) {
      return rawEdges;
    }
    const byKey = new Map<string, RawGraphEdge>(
      rawEdges.map((e) => [`${e.from_node_id}-${e.to_node_id}-${e.relation_type}`, e])
    );
    for (const e of nodeDetails.edges) {
      const key = `${e.from_node_id}-${e.to_node_id}-${e.relation_type}`;
      if (!byKey.has(key)) byKey.set(key, e);
    }
    return Array.from(byKey.values());
  }, [rawEdges, nodeDetails, targetNode]);

  const incomingCallers = useMemo(() => {
    if (!targetNode) return [];
    return effectiveEdges
      .filter((e) => e.to_node_id === targetNode.id && e.relation_type !== "defines")
      .map((e) => ({
        edge: e,
        node: rawNodesMap.get(e.from_node_id),
      }))
      .filter((c): c is { edge: RawGraphEdge; node: RawGraphNode } => Boolean(c.node));
  }, [targetNode, effectiveEdges, rawNodesMap]);

  const outgoingCallees = useMemo(() => {
    if (!targetNode) return [];
    return effectiveEdges
      .filter((e) => e.from_node_id === targetNode.id && e.relation_type !== "defines")
      .map((e) => ({
        edge: e,
        node: rawNodesMap.get(e.to_node_id),
      }))
      .filter((c): c is { edge: RawGraphEdge; node: RawGraphNode } => Boolean(c.node));
  }, [targetNode, effectiveEdges, rawNodesMap]);

  const targetNodeId = targetNode?.id ?? null;
  const showAllCallers = targetNodeId !== null && expandedCallersNodeId === targetNodeId;
  const showAllCallees = targetNodeId !== null && expandedCalleesNodeId === targetNodeId;

  useEffect(() => {
    if (!targetNode?.file_path || targetNode.file_path === "external") {
      setSourceData(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setErrText(null);

    axios
      .get<SourceResponse>(`${apiUrl}/api/source`, {
        params: {
          file_path: targetNode.file_path,
          start_line: Math.max(1, (targetNode.start_line || 1) - 1),
          end_line: (targetNode.end_line || targetNode.start_line || 20) + 2,
        },
      })
      .then((res) => {
        if (!cancelled) setSourceData(res.data);
      })
      .catch((err) => {
        if (!cancelled) {
          setErrText(err.response?.data?.detail || err.message || "Could not load source slice");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [apiUrl, targetNode]);

  const isOpen = Boolean(selectedElement && targetNode);

  return (
    <DrawerPanel
      open={isOpen}
      onClose={onClose}
      variant="dialog"
      title={targetNode ? targetNode.qualified_name || targetNode.name : ""}
      titleIcon={<Code2 size={15} color="#6366f1" />}
      titleStyle={{ fontWeight: 700, fontSize: "13px" }}
      titleBadge={
        targetNode ? (
          <span
            style={{
              fontSize: "10px",
              textTransform: "uppercase",
              padding: "1px 6px",
              borderRadius: 4,
              background: "rgba(99, 102, 241, 0.2)",
              color: "#a5b4fc",
            }}
          >
            {targetNode.kind}
          </span>
        ) : null
      }
      subtitle={
        targetNode ? (
          <div
            style={{
              fontSize: "0.6875rem",
              color: "var(--text-dim)",
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: 4,
              minWidth: 0,
              overflowWrap: "anywhere",
            }}
          >
            <FileCode size={12} aria-hidden="true" style={{ flexShrink: 0 }} />
            <span>
              {targetNode.file_path}:L{targetNode.start_line}-{targetNode.end_line}
            </span>
          </div>
        ) : null
      }
      closeLabel="Close code inspector"
      closeIcon={<X size={15} />}
      closeButtonStyle={{
        minWidth: "var(--target-min-size)",
        minHeight: "var(--target-min-size)",
        background: "transparent",
        border: "none",
        color: "var(--text-dim)",
        cursor: "pointer",
        padding: 4,
      }}
      className="glass-panel code-inspector-drawer"
      fallbackFocusRef={fallbackFocusRef}
      renderWrapper={(content) => (
        <Panel
          position="top-right"
          className={`code-inspector-panel ${isRightRailDocked ? "is-right-rail-docked" : "is-right-rail-stacked"}`}
        >
          {content}
        </Panel>
      )}
    >
      {targetNode && (
        <>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center" }}>
            <div style={{ flex: "1 1 160px", minWidth: 0 }}>
              <CallerGuardBadge
                apiUrl={apiUrl}
                symbolName={targetNode.name}
                filePath={targetNode.file_path}
              />
            </div>
            <VibeBundleButton apiUrl={apiUrl} symbolName={targetNode.name} />
          </div>

          <SplitAuditCard
            apiUrl={apiUrl}
            symbolName={targetNode.name}
            qualifiedName={targetNode.qualified_name}
            filePath={targetNode.file_path}
          />

          <SecurityAuditCard
            apiUrl={apiUrl}
            filePath={targetNode.file_path}
            startLine={targetNode.start_line}
            endLine={targetNode.end_line}
            onShowPath={onShowTracePath}
          />

          <QualityAuditCard
            apiUrl={apiUrl}
            filePath={targetNode.file_path}
            symbolName={targetNode.name}
            startLine={targetNode.start_line}
            endLine={targetNode.end_line}
          />

          {selectedEdge && calleeNode && (
            <div
              style={{
                fontSize: "11px",
                padding: "6px 8px",
                borderRadius: 6,
                background: "rgba(16, 185, 129, 0.12)",
                border: "1px solid rgba(16, 185, 129, 0.35)",
                color: "#6ee7b7",
              }}
            >
              Edge: <strong>{targetNode.qualified_name || targetNode.name}</strong> → [
              {selectedEdge.relation_type}]{" "}
              <strong>{calleeNode.qualified_name || calleeNode.name}</strong>
              {highlightCallLine ? ` at Line ${highlightCallLine}` : ""}
            </div>
          )}

          {effectiveDocstring && (
            <div
              style={{
                fontSize: "11px",
                color: "#cbd5e1",
                fontStyle: "italic",
                borderLeft: "2px solid #6366f1",
                paddingLeft: 8,
              }}
            >
              {effectiveDocstring}
            </div>
          )}

          {/* Symbol Connections & Drill-Down Section */}
          <section
            aria-labelledby={connectionsHeadingId}
            style={{
              background: "rgba(15, 23, 42, 0.75)",
              border: "1px solid rgba(255, 255, 255, 0.08)",
              borderRadius: "8px",
              padding: "10px",
              display: "flex",
              flexDirection: "column",
              gap: "8px",
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "6px",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 5, minWidth: 0 }}>
                <Network size={13} color="#818cf8" aria-hidden="true" style={{ flexShrink: 0 }} />
                <h3
                  id={connectionsHeadingId}
                  style={{
                    margin: 0,
                    fontSize: "0.6875rem",
                    fontWeight: 700,
                    color: "#cbd5e1",
                    textTransform: "uppercase",
                    letterSpacing: "0.5px",
                  }}
                >
                  Connections ({incomingCallers.length} In · {outgoingCallees.length} Out)
                </h3>
              </div>
              <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "5px" }}>
                {incomingCallers.length > 0 && onExpandCallers && (
                  <button
                    type="button"
                    onClick={() => onExpandCallers(targetNode.id)}
                    style={{
                      minWidth: "var(--target-min-size)",
                      minHeight: "var(--target-min-size)",
                      background: "rgba(245, 158, 11, 0.15)",
                      border: "1px solid rgba(245, 158, 11, 0.4)",
                      color: "#fcd34d",
                      borderRadius: "4px",
                      padding: "2px 6px",
                      fontSize: "10px",
                      fontWeight: 600,
                      cursor: "pointer",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      gap: "3px",
                    }}
                    title="Expand upstream callers onto canvas"
                  >
                    <ArrowUpRight size={11} /> Callers (+{incomingCallers.length})
                  </button>
                )}
                {outgoingCallees.length > 0 && onExpandCallees && (
                  <button
                    type="button"
                    onClick={() => onExpandCallees(targetNode.id)}
                    style={{
                      minWidth: "var(--target-min-size)",
                      minHeight: "var(--target-min-size)",
                      background: "rgba(99, 102, 241, 0.2)",
                      border: "1px solid rgba(99, 102, 241, 0.5)",
                      color: "#c7d2fe",
                      borderRadius: "4px",
                      padding: "2px 7px",
                      fontSize: "10px",
                      fontWeight: 600,
                      cursor: "pointer",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      gap: "3px",
                    }}
                    title="Expand all downstream calls onto canvas"
                  >
                    <ArrowDownRight size={11} /> Drill Down (+{outgoingCallees.length})
                  </button>
                )}
                {onExpandNodeConnections &&
                  (incomingCallers.length > 0 || outgoingCallees.length > 0) && (
                    <button
                      type="button"
                      onClick={() => onExpandNodeConnections(targetNode.id)}
                      style={{
                        minWidth: "var(--target-min-size)",
                        minHeight: "var(--target-min-size)",
                        background: "rgba(16, 185, 129, 0.15)",
                        border: "1px solid rgba(16, 185, 129, 0.4)",
                        color: "#6ee7b7",
                        borderRadius: "4px",
                        padding: "2px 6px",
                        fontSize: "10px",
                        fontWeight: 600,
                        cursor: "pointer",
                        display: "inline-flex",
                        alignItems: "center",
                        justifyContent: "center",
                      }}
                      title="Expand both callers and callees"
                    >
                      All
                    </button>
                  )}
              </div>
            </div>

            {/* Incoming Callers */}
            <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              <h4
                style={{
                  margin: 0,
                  fontSize: "10px",
                  color: "var(--text-muted)",
                  fontWeight: 600,
                }}
              >
                Incoming Callers ({incomingCallers.length})
              </h4>
              {incomingCallers.length === 0 ? (
                <div style={{ fontSize: "10px", color: "var(--text-muted)", fontStyle: "italic" }}>
                  No incoming callers (root / entrypoint)
                </div>
              ) : (
                <>
                  <ul
                    // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                    role="list"
                    className="vibe-semantic-list"
                    aria-label="Incoming callers"
                    style={{ display: "flex", flexDirection: "column", gap: "4px" }}
                  >
                    {(showAllCallers
                      ? incomingCallers
                      : incomingCallers.slice(0, INITIAL_CALLERS_LIMIT)
                    ).map(({ edge, node }) => {
                      const isRevealed = revealedNodeIds?.has(node.id);
                      const edgeId = getEdgeId(
                        edge.from_node_id,
                        edge.to_node_id,
                        edge.relation_type
                      );
                      const isSelectedEdge =
                        selectedElement?.type === "edge" && selectedElement.id === edgeId;
                      const lineLabel = edge.call_line ? ` at line ${edge.call_line}` : "";
                      const visibleEdgeLabel = edge.call_line ? `L${edge.call_line}` : "Edge";
                      return (
                        <li
                          key={edgeId}
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "6px",
                            padding: "3px 6px",
                            background: isSelectedEdge
                              ? "rgba(16, 185, 129, 0.14)"
                              : "rgba(0,0,0,0.25)",
                            border: isSelectedEdge
                              ? "1px solid rgba(16, 185, 129, 0.4)"
                              : "1px solid transparent",
                            borderRadius: "4px",
                            fontSize: "11px",
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "6px",
                              overflow: "hidden",
                            }}
                          >
                            <span
                              style={{
                                fontSize: "9px",
                                color: "#f59e0b",
                                background: "rgba(245, 158, 11, 0.15)",
                                padding: "1px 4px",
                                borderRadius: "3px",
                                flexShrink: 0,
                              }}
                            >
                              {edge.relation_type}
                            </span>
                            <span
                              style={{
                                color: "#e2e8f0",
                                textOverflow: "ellipsis",
                                overflow: "hidden",
                                whiteSpace: "nowrap",
                              }}
                              title={node.name}
                            >
                              {node.name}
                            </span>
                          </div>
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "4px",
                              flexShrink: 0,
                            }}
                          >
                            {onSelectEdge && (
                              <button
                                type="button"
                                onClick={() => onSelectEdge(edgeId)}
                                aria-label={`${visibleEdgeLabel}: Inspect ${edge.relation_type} edge from ${node.name} to ${targetNode.name}`}
                                aria-pressed={isSelectedEdge}
                                className={`drawer-edge-btn${isSelectedEdge ? " is-active" : ""}`}
                                title={`Inspect ${edge.relation_type} call site${lineLabel}`}
                              >
                                {visibleEdgeLabel}
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => {
                                if (onFocusNode) onFocusNode(node.id);
                              }}
                              aria-label={
                                isRevealed ? `Focus ${node.name}` : `+ Reveal ${node.name}`
                              }
                              style={{
                                minWidth: "var(--target-min-size)",
                                minHeight: "var(--target-min-size)",
                                display: "inline-flex",
                                alignItems: "center",
                                justifyContent: "center",
                                background: isRevealed
                                  ? "rgba(255,255,255,0.06)"
                                  : "rgba(99, 102, 241, 0.25)",
                                border: "none",
                                color: isRevealed
                                  ? "#94a3b8"
                                  : "var(--text-accent-indigo, #c7d2fe)",
                                borderRadius: "3px",
                                padding: "2px 6px",
                                fontSize: "10px",
                                cursor: "pointer",
                                flexShrink: 0,
                              }}
                            >
                              {isRevealed ? "Focus" : "+ Reveal"}
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  {incomingCallers.length > INITIAL_CALLERS_LIMIT && (
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedCallersNodeId((prev) =>
                          prev === targetNodeId ? null : targetNodeId
                        )
                      }
                      aria-expanded={showAllCallers}
                      className="drawer-connection-toggle-btn"
                    >
                      {showAllCallers
                        ? "Show fewer callers"
                        : `Show all ${incomingCallers.length} callers (+${incomingCallers.length - INITIAL_CALLERS_LIMIT} more)`}
                    </button>
                  )}
                </>
              )}
            </div>

            {/* Outgoing Callees */}
            <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              <h4
                style={{
                  margin: 0,
                  fontSize: "10px",
                  color: "var(--text-muted)",
                  fontWeight: 600,
                }}
              >
                Outgoing Callees ({outgoingCallees.length})
              </h4>
              {outgoingCallees.length === 0 ? (
                <div style={{ fontSize: "10px", color: "var(--text-muted)", fontStyle: "italic" }}>
                  Leaf node (no outgoing calls)
                </div>
              ) : (
                <>
                  <ul
                    // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                    role="list"
                    className="vibe-semantic-list"
                    aria-label="Outgoing callees"
                    style={{ display: "flex", flexDirection: "column", gap: "4px" }}
                  >
                    {(showAllCallees
                      ? outgoingCallees
                      : outgoingCallees.slice(0, INITIAL_CALLEES_LIMIT)
                    ).map(({ edge, node }) => {
                      const isRevealed = revealedNodeIds?.has(node.id);
                      const edgeId = getEdgeId(
                        edge.from_node_id,
                        edge.to_node_id,
                        edge.relation_type
                      );
                      const isSelectedEdge =
                        selectedElement?.type === "edge" && selectedElement.id === edgeId;
                      const lineLabel = edge.call_line ? ` at line ${edge.call_line}` : "";
                      const visibleEdgeLabel = edge.call_line ? `L${edge.call_line}` : "Edge";
                      return (
                        <li
                          key={edgeId}
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "6px",
                            padding: "3px 6px",
                            background: isSelectedEdge
                              ? "rgba(16, 185, 129, 0.14)"
                              : "rgba(0,0,0,0.25)",
                            border: isSelectedEdge
                              ? "1px solid rgba(16, 185, 129, 0.4)"
                              : "1px solid transparent",
                            borderRadius: "4px",
                            fontSize: "11px",
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "6px",
                              overflow: "hidden",
                            }}
                          >
                            <span
                              style={{
                                fontSize: "9px",
                                color: "#818cf8",
                                background: "rgba(99, 102, 241, 0.15)",
                                padding: "1px 4px",
                                borderRadius: "3px",
                                flexShrink: 0,
                              }}
                            >
                              {edge.relation_type}
                            </span>
                            <span
                              style={{
                                color: "#e2e8f0",
                                textOverflow: "ellipsis",
                                overflow: "hidden",
                                whiteSpace: "nowrap",
                              }}
                              title={node.qualified_name || node.name}
                            >
                              {node.name}
                            </span>
                          </div>
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "4px",
                              flexShrink: 0,
                            }}
                          >
                            {onSelectEdge && (
                              <button
                                type="button"
                                onClick={() => onSelectEdge(edgeId)}
                                aria-label={`${visibleEdgeLabel}: Inspect ${edge.relation_type} edge from ${targetNode.name} to ${node.name}`}
                                aria-pressed={isSelectedEdge}
                                className={`drawer-edge-btn${isSelectedEdge ? " is-active" : ""}`}
                                title={`Inspect ${edge.relation_type} call site${lineLabel}`}
                              >
                                {visibleEdgeLabel}
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => {
                                if (onFocusNode) onFocusNode(node.id);
                              }}
                              aria-label={
                                isRevealed ? `Focus ${node.name}` : `+ Reveal ${node.name}`
                              }
                              style={{
                                minWidth: "var(--target-min-size)",
                                minHeight: "var(--target-min-size)",
                                display: "inline-flex",
                                alignItems: "center",
                                justifyContent: "center",
                                background: isRevealed
                                  ? "rgba(255,255,255,0.06)"
                                  : "rgba(16, 185, 129, 0.25)",
                                border: "none",
                                color: isRevealed ? "#94a3b8" : "#34d399",
                                borderRadius: "3px",
                                padding: "2px 6px",
                                fontSize: "10px",
                                cursor: "pointer",
                                flexShrink: 0,
                              }}
                            >
                              {isRevealed ? "Focus" : "+ Reveal"}
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  {outgoingCallees.length > INITIAL_CALLEES_LIMIT && (
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedCalleesNodeId((prev) =>
                          prev === targetNodeId ? null : targetNodeId
                        )
                      }
                      aria-expanded={showAllCallees}
                      className="drawer-connection-toggle-btn"
                    >
                      {showAllCallees
                        ? "Show fewer callees"
                        : `Show all ${outgoingCallees.length} callees (+${outgoingCallees.length - INITIAL_CALLEES_LIMIT} more)`}
                    </button>
                  )}
                </>
              )}
            </div>
          </section>

          <section
            aria-label="Source code preview"
            // biome-ignore lint/a11y/noNoninteractiveTabindex: scrollable code region requires keyboard focus access (WCAG 2.1.1)
            tabIndex={0}
            style={{
              background: "#090a0f",
              border: "1px solid rgba(255,255,255,0.08)",
              borderRadius: 8,
              padding: "10px",
              overflowY: "auto",
              overflowX: "auto",
              scrollPaddingTop: "12px",
              scrollPaddingBottom: "12px",
              fontFamily: "'JetBrains Mono', 'Fira Code', monospace",
              fontSize: "0.71875rem",
              lineHeight: 1.5,
              maxWidth: "100%",
            }}
          >
            <StatusRegion
              politeness="polite"
              visuallyHidden={!loading}
              style={loading ? { color: "var(--text-dim)" } : undefined}
            >
              {loading ? "Loading source slice..." : null}
            </StatusRegion>
            <StatusRegion
              politeness="assertive"
              visuallyHidden={!errText}
              style={errText ? { color: "#f87171" } : undefined}
            >
              {errText || null}
            </StatusRegion>
            {!loading &&
              !errText &&
              sourceData?.source_code.split("\n").map((line, idx) => {
                const match = /^(\d+):/.exec(line);
                const lineNum = match ? Number(match[1]) : null;
                const isCallLine = highlightCallLine !== null && lineNum === highlightCallLine;
                return (
                  <div
                    key={`source-line-${lineNum ?? idx}`}
                    data-line-number={lineNum ?? undefined}
                    data-highlighted={isCallLine ? "true" : undefined}
                    style={{
                      whiteSpace: "pre",
                      padding: "1px 6px",
                      borderRadius: 4,
                      background: isCallLine ? "rgba(16, 185, 129, 0.22)" : "transparent",
                      borderLeft: isCallLine ? "3px solid #10b981" : "3px solid transparent",
                    }}
                  >
                    {line}
                  </div>
                );
              })}
          </section>
        </>
      )}
    </DrawerPanel>
  );
};
