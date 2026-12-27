import axios from "axios";
import {
  Activity,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Code,
  FolderGit2,
  GitBranch,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import React, { useEffect, useMemo, useState } from "react";
import {
  AccessibleTabs,
  Disclosure,
  IconButton,
  SearchInput,
  ToggleButton,
  ToggleGroup,
} from "../../../components/ui";
import type {
  AgentFocusEvent,
  LayoutMode,
  ProjectStatusUI,
  RawGraphEdge,
  RawGraphNode,
  SelectedElement,
  TracePathResponse,
  ViewMode,
  WorkspaceMode,
} from "../types";
import { AgentRadarBadge } from "./AgentRadarBadge";

interface MapHeaderProps {
  apiUrl?: string;
  workspaceMode: WorkspaceMode;
  onWorkspaceModeChange: (mode: WorkspaceMode) => void;
  filter: string;
  onFilterChange: (val: string) => void;
  loading: boolean;
  onRefresh: () => void;
  totalSymbols: number;
  totalEdges: number;
  visibleSymbols: number;
  layoutMode: LayoutMode;
  viewMode: ViewMode;
  onViewModeChange: (mode: ViewMode) => void;
  onResetToRoots: () => void;
  isSidebarOpen: boolean;
  onToggleSidebar: () => void;
  sidebarId?: string;
  sidebarTriggerRef?: React.Ref<HTMLButtonElement>;
  activeTrace: TracePathResponse | null;
  onResetTrace?: () => void;
  lastUpdate: string;
  followAgent: boolean;
  onToggleFollowAgent: (enabled: boolean) => void;
  lastAgentEvent: AgentFocusEvent | null;
  selectedElement?: SelectedElement | null;
  rawNodes?: RawGraphNode[];
  rawEdges?: RawGraphEdge[];
  revealedNodeIds?: Set<string>;
  onFocusNode?: (nodeId: string) => void;
  webGpuTurbo?: boolean;
  onToggleWebGpuTurbo?: (enabled: boolean) => void;
  rendererMode?: "webgpu" | "webgl" | "canvas2d" | "off";
  liveFps?: number;
}

export const MapHeader: React.FC<MapHeaderProps> = ({
  apiUrl = "http://127.0.0.1:8000",
  workspaceMode,
  onWorkspaceModeChange,
  filter,
  onFilterChange,
  loading,
  onRefresh,
  totalSymbols,
  totalEdges,
  visibleSymbols,
  viewMode,
  onViewModeChange,
  onResetToRoots,
  isSidebarOpen,
  onToggleSidebar,
  sidebarId,
  sidebarTriggerRef,
  activeTrace,
  onResetTrace,
  lastUpdate,
  followAgent,
  onToggleFollowAgent,
  lastAgentEvent,
  selectedElement,
  rawNodes,
  rawEdges,
  revealedNodeIds,
  onFocusNode,
  webGpuTurbo = false,
  onToggleWebGpuTurbo,
  rendererMode = "canvas2d",
  liveFps = 60,
}) => {
  const [projectStatus, setProjectStatus] = useState<ProjectStatusUI | null>(null);
  const [showProjectDropdown, setShowProjectDropdown] = useState(false);
  const [isNarrowViewport, setIsNarrowViewport] = useState(() =>
    typeof window !== "undefined" ? window.matchMedia("(max-width: 767px)").matches : false
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(max-width: 767px)");
    const onChange = (e: MediaQueryListEvent) => setIsNarrowViewport(e.matches);
    setIsNarrowViewport(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    let mounted = true;
    axios
      .get<ProjectStatusUI>(`${apiUrl}/api/project`)
      .then((res) => {
        if (mounted && res.data) {
          setProjectStatus(res.data);
        }
      })
      .catch(() => {
        // Fallback gracefully if endpoint is unreachable
      });
    return () => {
      mounted = false;
    };
  }, [apiUrl]);

  const breadcrumbs = useMemo(() => {
    if (
      !selectedElement ||
      selectedElement.type !== "node" ||
      !rawNodes ||
      !rawEdges ||
      !revealedNodeIds
    ) {
      return [];
    }
    const target = rawNodes.find((n) => n.id === selectedElement.id);
    if (!target) return [];

    const chain: RawGraphNode[] = [target];
    const visited = new Set<string>([target.id]);
    let curr = target;

    while (chain.length < 5) {
      const incoming = rawEdges.find(
        (e) =>
          e.to_node_id === curr.id &&
          e.relation_type !== "defines" &&
          revealedNodeIds.has(e.from_node_id) &&
          !visited.has(e.from_node_id)
      );
      if (!incoming) break;
      const caller = rawNodes.find((n) => n.id === incoming.from_node_id);
      if (!caller) break;
      chain.unshift(caller);
      visited.add(caller.id);
      curr = caller;
    }

    return chain;
  }, [selectedElement, rawNodes, rawEdges, revealedNodeIds]);
  const secondaryMapTools = workspaceMode === "map" && (
    <>
      <SearchInput
        label="Search symbols"
        placeholder="Search symbols..."
        clearLabel="Clear symbol search"
        value={filter}
        onChange={onFilterChange}
        iconSize={15}
        iconStyle={{ left: 11 }}
        containerStyle={
          isNarrowViewport
            ? { flex: "1 1 100%", minWidth: 0, maxWidth: "100%" }
            : { flexShrink: 1, minWidth: 160, maxWidth: 240 }
        }
      />

      <div style={{ display: "flex", alignItems: "center", gap: 8, maxWidth: "100%" }}>
        <button
          type="button"
          className="vibe-btn vibe-btn-primary"
          onClick={onRefresh}
          disabled={loading}
          title="Re-fetch symbols and edges from database"
        >
          <RefreshCw size={15} className={loading ? "spin" : ""} aria-hidden="true" />
          {loading ? "Syncing..." : "Sync Graph"}
        </button>
      </div>

      <AgentRadarBadge
        followAgent={followAgent}
        onToggleFollow={onToggleFollowAgent}
        lastAgentEvent={lastAgentEvent}
      />

      {/* GPU Hardware Acceleration Toggle (WebGL2 batch pipeline / Canvas2D fallback) */}
      <ToggleButton
        pressed={webGpuTurbo}
        className={`vibe-btn ${webGpuTurbo ? "vibe-btn-primary" : "vibe-btn-ghost"}`}
        onClick={() => onToggleWebGpuTurbo?.(!webGpuTurbo)}
        title="Toggle WebGL2 / Hardware-Accelerated Batch Canvas (WebGPU experimental)"
        style={{
          padding: "0.25rem 0.625rem",
          fontSize: "0.75rem",
          borderColor: webGpuTurbo ? "rgba(99, 102, 241, 0.8)" : "var(--border-color)",
          boxShadow: webGpuTurbo ? "0 0 10px rgba(99, 102, 241, 0.35)" : "none",
        }}
      >
        <Sparkles
          size={14}
          aria-hidden="true"
          style={{ color: webGpuTurbo ? "#818cf8" : "inherit" }}
        />
        <span>
          {webGpuTurbo ? `⚡ GPU (${rendererMode.toUpperCase()}) ${liveFps} FPS` : "⚡ GPU Turbo"}
        </span>
      </ToggleButton>
    </>
  );

  return (
    <header className="vibe-header glass-panel">
      {/* Brand & Hierarchy Sidebar Toggle */}
      <div className="vibe-header-brand">
        {workspaceMode === "map" && (
          <IconButton
            ref={sidebarTriggerRef}
            label={isSidebarOpen ? "Close Code Hierarchy Sidebar" : "Open Code Hierarchy Sidebar"}
            pressed={isSidebarOpen}
            expanded={isSidebarOpen}
            controls={sidebarId}
            className={`vibe-btn vibe-btn-icon ${isSidebarOpen ? "vibe-btn-active" : ""}`}
            onClick={onToggleSidebar}
            icon={isSidebarOpen ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}
          />
        )}

        <div className="vibe-header-title-group">
          <Activity size={20} color="#6366f1" aria-hidden="true" />
          {workspaceMode === "map" ? (
            <h1
              style={{
                margin: 0,
                fontSize: "0.9375rem",
                fontWeight: 700,
                letterSpacing: "-0.02em",
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "8px",
              }}
            >
              <span>VIBEGRAPH</span>
              <span
                style={{
                  opacity: 0.5,
                  fontWeight: 400,
                  fontSize: "0.75rem",
                  borderLeft: "1px solid rgba(255,255,255,0.2)",
                  paddingLeft: "8px",
                }}
              >
                ARCHITECTURE MAP
              </span>
            </h1>
          ) : (
            <div
              style={{
                margin: 0,
                fontSize: "0.9375rem",
                fontWeight: 700,
                letterSpacing: "-0.02em",
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "8px",
              }}
            >
              <span>VIBEGRAPH</span>
              <span
                style={{
                  opacity: 0.5,
                  fontWeight: 400,
                  fontSize: "0.75rem",
                  borderLeft: "1px solid rgba(255,255,255,0.2)",
                  paddingLeft: "8px",
                }}
              >
                ARCHITECTURE MAP
              </span>
            </div>
          )}

          {projectStatus && (
            <Disclosure
              open={showProjectDropdown}
              onOpenChange={setShowProjectDropdown}
              haspopup="true"
              closeOnEscape
            >
              {({ open, triggerProps, panelProps, containerProps }) => (
                <div {...containerProps} style={{ position: "relative" }}>
                  <button
                    {...triggerProps}
                    className="vibe-stat-chip"
                    style={{
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 5,
                      padding: "2px 8px",
                      fontSize: "11px",
                      fontWeight: 600,
                      background: projectStatus.is_federated
                        ? "rgba(168, 85, 247, 0.15)"
                        : "rgba(255, 255, 255, 0.05)",
                      borderColor: projectStatus.is_federated
                        ? "rgba(168, 85, 247, 0.35)"
                        : "rgba(255, 255, 255, 0.1)",
                      color: projectStatus.is_federated ? "#e9d5ff" : "rgba(255, 255, 255, 0.7)",
                    }}
                    title={
                      projectStatus.is_federated
                        ? `Federated Multi-Repo: ${projectStatus.project_name} (${projectStatus.member_count} repos)`
                        : `Project: ${projectStatus.project_name}`
                    }
                  >
                    {projectStatus.is_federated ? (
                      <GitBranch size={12} color="#c084fc" aria-hidden="true" />
                    ) : (
                      <FolderGit2 size={12} color="#94a3b8" aria-hidden="true" />
                    )}
                    <span>{projectStatus.project_name}</span>
                    {projectStatus.is_federated && (
                      <span style={{ opacity: 0.7, fontSize: "10px" }}>
                        ({projectStatus.member_count} repos)
                      </span>
                    )}
                    <ChevronDown size={10} style={{ opacity: 0.6 }} aria-hidden="true" />
                  </button>

                  {open && (
                    <div {...panelProps} className="vibe-header-project-dropdown">
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          marginBottom: 6,
                          paddingBottom: 4,
                          borderBottom: "1px solid rgba(255, 255, 255, 0.08)",
                        }}
                      >
                        <span style={{ fontSize: "11px", fontWeight: 700, color: "#e2e8f0" }}>
                          {projectStatus.is_federated
                            ? "Federated Member Repos"
                            : "Project Workspace"}
                        </span>
                        <span
                          style={{
                            fontSize: "10px",
                            color: projectStatus.is_federated ? "#c084fc" : "#94a3b8",
                          }}
                        >
                          {projectStatus.storage}
                        </span>
                      </div>
                      <div
                        style={{
                          display: "flex",
                          flexDirection: "column",
                          gap: 4,
                          maxHeight: 200,
                          overflowY: "auto",
                        }}
                      >
                        {projectStatus.members.map((m) => (
                          <div
                            key={m.name}
                            style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              padding: "4px 6px",
                              borderRadius: 4,
                              background: "rgba(255, 255, 255, 0.03)",
                              fontSize: "11px",
                            }}
                          >
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: 6,
                                overflow: "hidden",
                              }}
                            >
                              <span
                                style={{
                                  width: 6,
                                  height: 6,
                                  borderRadius: "50%",
                                  background: m.exists ? "#34d399" : "#f87171",
                                  flexShrink: 0,
                                }}
                              />
                              <span
                                style={{
                                  fontWeight: 600,
                                  color: "#f1f5f9",
                                  textOverflow: "ellipsis",
                                  overflow: "hidden",
                                  whiteSpace: "nowrap",
                                }}
                              >
                                {m.name}
                              </span>
                            </div>
                            <span style={{ fontSize: "10px", color: "#94a3b8", flexShrink: 0 }}>
                              {m.node_count ?? 0} symbols
                            </span>
                          </div>
                        ))}
                      </div>
                      {projectStatus.is_federated && (
                        <div
                          style={{
                            marginTop: 6,
                            paddingTop: 4,
                            borderTop: "1px solid rgba(255, 255, 255, 0.08)",
                            fontSize: "10px",
                            color: "#94a3b8",
                            display: "flex",
                            justifyContent: "space-between",
                          }}
                        >
                          <span>Cross-repo contracts:</span>
                          <strong style={{ color: "#38bdf8" }}>
                            {projectStatus.cross_repo_link_count} links
                          </strong>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </Disclosure>
          )}
        </div>
      </div>

      {/* Primary 3-Workspace Switcher */}
      <AccessibleTabs
        label="Primary Workspace Mode"
        idPrefix="workspace"
        activeId={workspaceMode}
        onChange={onWorkspaceModeChange}
        className="vibe-segmented-control"
        tabStyle={{ display: "flex", alignItems: "center", gap: 6 }}
        tabs={[
          {
            id: "map",
            label: (
              <>
                <Layers size={13} aria-hidden="true" />
                Map Room
              </>
            ),
          },
          {
            id: "dashboard",
            label: (
              <>
                <ShieldCheck size={13} color="#34d399" aria-hidden="true" />
                Quality Gate
              </>
            ),
          },
          {
            id: "docs",
            label: (
              <>
                <BookOpen size={13} color="#a855f7" aria-hidden="true" />
                Docs
              </>
            ),
          },
        ]}
      />

      {/* Map Room Specific Controls */}
      {workspaceMode === "map" && (
        <>
          <ToggleGroup label="Map View Mode">
            <ToggleButton
              pressed={viewMode === "explorer"}
              className={`vibe-segment-btn ${viewMode === "explorer" ? "active" : ""}`}
              onClick={() => onViewModeChange("explorer")}
              title="On-demand progressive disclosure: start with entrypoints and expand branches"
            >
              Hierarchical Explorer
            </ToggleButton>
            <ToggleButton
              pressed={viewMode === "full"}
              className={`vibe-segment-btn ${viewMode === "full" ? "active" : ""}`}
              onClick={() => onViewModeChange("full")}
              title="Bird's-eye view of all symbols and districts"
            >
              Full Map
            </ToggleButton>
          </ToggleGroup>

          {viewMode === "explorer" && (
            <button
              type="button"
              className="vibe-btn"
              onClick={onResetToRoots}
              title="Reset canvas back to root entrypoints (main & endpoints)"
            >
              <Sparkles size={14} color="#818cf8" aria-hidden="true" />
              Roots
            </button>
          )}
        </>
      )}

      {/* Active Branch Breadcrumbs (Explorer Mode) */}
      {workspaceMode === "map" && viewMode === "explorer" && breadcrumbs.length > 1 && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "3px",
            background: "rgba(15, 23, 42, 0.75)",
            border: "1px solid rgba(255, 255, 255, 0.08)",
            borderRadius: "6px",
            padding: "2px 6px",
            fontSize: "11px",
            overflow: "hidden",
            flexShrink: 1,
            maxWidth: "360px",
          }}
        >
          {breadcrumbs.map((crumb, idx) => {
            const isLast = idx === breadcrumbs.length - 1;
            const dotColor =
              crumb.kind === "endpoint"
                ? "#f59e0b"
                : crumb.kind === "class"
                  ? "#c084fc"
                  : "#818cf8";
            return (
              <React.Fragment key={crumb.id}>
                {idx > 0 && <ChevronRight size={11} color="rgba(255, 255, 255, 0.3)" />}
                <button
                  type="button"
                  onClick={() => onFocusNode?.(crumb.id)}
                  style={{
                    background: isLast ? "rgba(99, 102, 241, 0.22)" : "transparent",
                    border: isLast ? "1px solid rgba(99, 102, 241, 0.4)" : "none",
                    color: isLast ? "#c7d2fe" : "#94a3b8",
                    borderRadius: "4px",
                    padding: "2px 5px",
                    cursor: "pointer",
                    display: "flex",
                    alignItems: "center",
                    gap: "4px",
                    fontSize: "10.5px",
                    fontWeight: isLast ? 600 : 400,
                    maxWidth: "110px",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                  title={`Focus ${crumb.qualified_name || crumb.name}`}
                >
                  <span
                    style={{
                      width: 5,
                      height: 5,
                      borderRadius: "50%",
                      background: dotColor,
                      flexShrink: 0,
                    }}
                  />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{crumb.name}</span>
                </button>
              </React.Fragment>
            );
          })}
        </div>
      )}

      {/* Secondary Map Room Tools: inline on desktop, grouped in Disclosure below 768px */}
      {workspaceMode === "map" &&
        (isNarrowViewport ? (
          <Disclosure closeOnEscape>
            {({ open, triggerProps, panelProps, containerProps }) => (
              <div {...containerProps} className="vibe-header-tools-disclosure">
                <button
                  {...triggerProps}
                  className={`vibe-btn ${open ? "vibe-btn-active" : ""}`}
                  style={{ alignSelf: "flex-start" }}
                >
                  <SlidersHorizontal size={14} aria-hidden="true" />
                  <span>Map Tools</span>
                  <ChevronDown
                    size={13}
                    aria-hidden="true"
                    style={{
                      transform: open ? "rotate(180deg)" : "none",
                      transition: "transform 0.15s ease",
                    }}
                  />
                </button>
                {open && (
                  <div {...panelProps} className="vibe-header-tools-panel">
                    {secondaryMapTools}
                  </div>
                )}
              </div>
            )}
          </Disclosure>
        ) : (
          secondaryMapTools
        ))}

      {/* Active Tracepath Pill */}
      {workspaceMode === "map" && activeTrace?.found && (
        <div
          className="vibe-stat-chip"
          style={{
            background: "rgba(99, 102, 241, 0.2)",
            borderColor: "rgba(99, 102, 241, 0.45)",
            color: "#e0e7ff",
          }}
        >
          <span style={{ fontWeight: 600, color: "#818cf8" }}>Trace:</span>
          {activeTrace.paths && activeTrace.paths.length > 1 && (
            <span
              className={
                activeTrace.activeRouteIndex === 1
                  ? "vibe-route-btn-active-2"
                  : activeTrace.activeRouteIndex === 2
                    ? "vibe-route-btn-active-3"
                    : "vibe-route-btn-active-1"
              }
              style={{
                fontSize: "0.625rem",
                padding: "1px 5px",
                borderRadius: 3,
              }}
            >
              Route {(activeTrace.activeRouteIndex ?? 0) + 1}/{activeTrace.paths.length}
            </span>
          )}
          <span style={{ overflowWrap: "anywhere" }}>
            {activeTrace.from_symbol} ➔ {activeTrace.to_symbol}
          </span>
          <span style={{ opacity: 0.7, fontSize: "0.6875rem" }}>
            ({activeTrace.hops.length} hop{activeTrace.hops.length > 1 ? "s" : ""})
          </span>
          {onResetTrace && (
            <IconButton
              label="Clear Trace (Return to Architecture Map)"
              onClick={onResetTrace}
              icon={<X size={12} />}
              style={{
                background: "rgba(255, 255, 255, 0.1)",
                border: "none",
                borderRadius: "var(--radius-sm)",
                color: "#fff",
                cursor: "pointer",
                padding: "2px 4px",
                display: "flex",
                alignItems: "center",
                marginLeft: 4,
              }}
            />
          )}
        </div>
      )}

      {/* Responsive Standardized Stats Chip */}
      <div className="vibe-stat-chip vibe-header-stats">
        <Layers size={14} style={{ color: "#6366f1" }} />
        <span>
          {visibleSymbols < totalSymbols && visibleSymbols > 0
            ? `${visibleSymbols} / ${totalSymbols}`
            : `${totalSymbols || visibleSymbols}`}
        </span>
        <div style={{ width: 1, height: 14, background: "var(--border-color)" }} />
        <Code size={14} style={{ color: "#a855f7" }} />
        <span>{totalEdges}</span>
        {lastUpdate && (
          <>
            <div style={{ width: 1, height: 14, background: "var(--border-color)" }} />
            <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>{lastUpdate}</span>
          </>
        )}
      </div>
    </header>
  );
};
