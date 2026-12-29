import axios from "axios";
import {
  Activity,
  AlertCircle,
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
  Sparkles,
  X,
} from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AccessibleTabs,
  Disclosure,
  IconButton,
  ScrollRegion,
  SearchInput,
  StatusBadge,
  SymbolKindBadge,
  ToggleButton,
  ToggleGroup,
} from "../../../components/ui";
import { MAP_ROOM_COPY } from "../../../lib/uiCopy";
import { API_URL } from "../hooks/useMapRoomState";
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
  apiUrl = API_URL,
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
}) => {
  const [projectStatus, setProjectStatus] = useState<ProjectStatusUI | null>(null);
  const [projectError, setProjectError] = useState<string | null>(null);
  const [projectLoading, setProjectLoading] = useState(false);
  const [showProjectDropdown, setShowProjectDropdown] = useState(false);
  const [showToolsPopover, setShowToolsPopover] = useState(false);

  const fetchProjectStatus = useCallback(async () => {
    setProjectLoading(true);
    setProjectError(null);
    try {
      const res = await axios.get<ProjectStatusUI>(`${apiUrl}/api/project`);
      if (res.data) {
        setProjectStatus(res.data);
      }
    } catch (err: unknown) {
      setProjectStatus(null);
      if (axios.isAxiosError(err)) {
        setProjectError(err.response?.data?.detail || err.message || "Unable to reach backend");
      } else {
        setProjectError(err instanceof Error ? err.message : "Unable to load project status");
      }
    } finally {
      setProjectLoading(false);
    }
  }, [apiUrl]);

  useEffect(() => {
    void fetchProjectStatus();
  }, [fetchProjectStatus]);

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

  const statsChip = (
    <div className="vibe-stat-chip vibe-header-stats">
      <Layers size={14} style={{ color: "#818cf8" }} aria-hidden="true" />
      <span>
        {visibleSymbols < totalSymbols && visibleSymbols > 0
          ? `${visibleSymbols} / ${totalSymbols}`
          : `${totalSymbols || visibleSymbols}`}
      </span>
      <div style={{ width: 1, height: 14, background: "var(--border-color)" }} />
      <Code size={14} style={{ color: "#c084fc" }} aria-hidden="true" />
      <span>{totalEdges}</span>
      {lastUpdate && (
        <>
          <div style={{ width: 1, height: 14, background: "var(--border-color)" }} />
          <span style={{ fontSize: "11px", color: "var(--text-dim)" }}>{lastUpdate}</span>
        </>
      )}
    </div>
  );

  const projectChipLabel = projectStatus
    ? projectStatus.project_name
    : projectError
      ? "Workspace offline"
      : "Loading project...";

  return (
    <header className="vibe-header glass-panel">
      {/* Left Group: Sidebar Toggle, VibeTrace Brand, Project Workspace Dropdown */}
      <div className="vibe-header-brand">
        {workspaceMode === "map" && (
          <IconButton
            ref={sidebarTriggerRef}
            label={isSidebarOpen ? "Close Code Hierarchy Sidebar" : "Open Code Hierarchy Sidebar"}
            pressed={isSidebarOpen}
            expanded={isSidebarOpen}
            controls={isSidebarOpen ? sidebarId : undefined}
            className={`vibe-btn vibe-btn-icon ${isSidebarOpen ? "vibe-btn-active" : ""}`}
            onClick={onToggleSidebar}
            icon={isSidebarOpen ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}
          />
        )}

        <div className="vibe-header-title-group">
          <span className="vibe-brand-icon" aria-hidden="true">
            <Activity size={16} color="#818cf8" />
          </span>
          {workspaceMode === "map" ? (
            <h1 className="vibe-brand-title">VibeTrace</h1>
          ) : (
            <div className="vibe-brand-title">VibeTrace</div>
          )}

          {(projectStatus || projectError) && (
            <Disclosure
              open={showProjectDropdown}
              onOpenChange={setShowProjectDropdown}
              closeOnEscape
              portal
            >
              {({ open, triggerProps, panelProps, containerProps, renderPanel }) => (
                <div {...containerProps} style={{ position: "relative" }}>
                  <button
                    {...triggerProps}
                    className="vibe-btn vibe-btn-sm vibe-project-chip"
                    style={{
                      background: projectError
                        ? "rgba(245, 158, 11, 0.14)"
                        : projectStatus?.is_federated
                          ? "rgba(168, 85, 247, 0.15)"
                          : "rgba(255, 255, 255, 0.04)",
                      borderColor: projectError
                        ? "rgba(245, 158, 11, 0.45)"
                        : projectStatus?.is_federated
                          ? "rgba(168, 85, 247, 0.4)"
                          : "rgba(255, 255, 255, 0.12)",
                      color: projectError
                        ? "#fde68a"
                        : projectStatus?.is_federated
                          ? "#e9d5ff"
                          : "#e2e8f0",
                    }}
                    title={
                      projectError
                        ? `Project workspace unavailable: ${projectError}`
                        : projectStatus?.is_federated
                          ? `Federated Multi-Repo: ${projectStatus.project_name} (${projectStatus.member_count} repos)`
                          : `Project: ${projectStatus?.project_name ?? ""}`
                    }
                  >
                    {projectError ? (
                      <AlertCircle size={13} color="#fbbf24" aria-hidden="true" />
                    ) : projectStatus?.is_federated ? (
                      <GitBranch size={13} color="#c084fc" aria-hidden="true" />
                    ) : (
                      <FolderGit2 size={13} color="#94a3b8" aria-hidden="true" />
                    )}
                    <span>{projectChipLabel}</span>
                    {projectStatus?.is_federated && (
                      <span style={{ opacity: 0.85, fontSize: "10px" }}>
                        ({projectStatus.member_count} repos)
                      </span>
                    )}
                    <ChevronDown
                      size={12}
                      aria-hidden="true"
                      style={{
                        opacity: 0.75,
                        transform: open ? "rotate(180deg)" : "none",
                        transition: "transform 0.15s ease",
                      }}
                    />
                  </button>

                  {renderPanel(
                    <div {...panelProps} className="vibe-header-project-dropdown">
                      {projectStatus ? (
                        <>
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              marginBottom: 8,
                              paddingBottom: 6,
                              borderBottom: "1px solid rgba(255, 255, 255, 0.08)",
                            }}
                          >
                            <span style={{ fontSize: "12px", fontWeight: 700, color: "#f1f5f9" }}>
                              {projectStatus.is_federated
                                ? "Federated Member Repos"
                                : "Project Workspace"}
                            </span>
                            <span
                              style={{
                                fontSize: "11px",
                                color: projectStatus.is_federated ? "#c084fc" : "#94a3b8",
                              }}
                            >
                              {projectStatus.storage}
                            </span>
                          </div>
                          <ScrollRegion
                            aria-label={
                              projectStatus.is_federated
                                ? "Federated member repositories"
                                : "Project workspace repositories"
                            }
                            style={{
                              display: "flex",
                              flexDirection: "column",
                              gap: 4,
                              maxHeight: 220,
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
                                  padding: "5px 8px",
                                  borderRadius: 6,
                                  background: "rgba(255, 255, 255, 0.04)",
                                  fontSize: "11px",
                                }}
                              >
                                <div
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    overflow: "hidden",
                                    minWidth: 0,
                                  }}
                                >
                                  <StatusBadge status={m.exists ? "available" : "missing"} />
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
                                <span style={{ fontSize: "11px", color: "#cbd5e1", flexShrink: 0 }}>
                                  {m.node_count ?? 0} symbols
                                </span>
                              </div>
                            ))}
                          </ScrollRegion>
                          {projectStatus.is_federated && (
                            <div
                              style={{
                                marginTop: 8,
                                paddingTop: 6,
                                borderTop: "1px solid rgba(255, 255, 255, 0.08)",
                                fontSize: "11px",
                                color: "#cbd5e1",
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
                        </>
                      ) : (
                        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: 6,
                              fontSize: "12px",
                              fontWeight: 700,
                              color: "#fde68a",
                            }}
                          >
                            <AlertCircle size={14} aria-hidden="true" />
                            <span>Project Workspace Unavailable</span>
                          </div>
                          <p
                            style={{
                              margin: 0,
                              fontSize: "11px",
                              lineHeight: 1.5,
                              color: "#cbd5e1",
                            }}
                          >
                            Could not load workspace metadata from <code>{apiUrl}/api/project</code>
                            : {projectError}
                          </p>
                          <button
                            type="button"
                            className="vibe-btn vibe-btn-sm"
                            onClick={() => void fetchProjectStatus()}
                            disabled={projectLoading}
                            style={{ alignSelf: "flex-start" }}
                          >
                            <RefreshCw
                              size={12}
                              className={projectLoading ? "spin" : ""}
                              aria-hidden="true"
                            />
                            <span>{projectLoading ? "Retrying..." : "Retry"}</span>
                          </button>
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

      {/* Center Group: Primary 3-Workspace Switcher */}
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

      {/* Right Group: Compact Search, Sync Graph, Active Trace Pill, Tools Overflow Menu */}
      <div className="vibe-header-actions">
        {workspaceMode === "map" && (
          <>
            <SearchInput
              label="Search symbols"
              placeholder="Search symbols..."
              clearLabel="Clear symbol search"
              value={filter}
              onChange={onFilterChange}
              iconSize={14}
              iconStyle={{ left: 10 }}
              containerStyle={{ flex: "1 1 160px", minWidth: 140, maxWidth: 190 }}
            />

            <button
              type="button"
              className="vibe-btn vibe-btn-primary"
              onClick={onRefresh}
              disabled={loading}
              title="Re-fetch symbols and edges from database"
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} aria-hidden="true" />
              <span>{loading ? "Syncing..." : "Sync Graph"}</span>
            </button>

            <Disclosure
              open={showToolsPopover}
              onOpenChange={setShowToolsPopover}
              haspopup="true"
              closeOnEscape
            >
              {({ open, triggerProps, panelProps, containerProps }) => (
                <div {...containerProps} className="vibe-header-tools-disclosure">
                  <button
                    {...triggerProps}
                    className={`vibe-btn ${open ? "vibe-btn-active" : ""}`}
                    title="Map Room view modes, AI agent tracking, GPU acceleration, and graph stats"
                  >
                    <span>Tools</span>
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
                    <div {...panelProps} className="vibe-header-tools-popover">
                      <div className="vibe-tools-section">
                        <span className="vibe-tools-section-label">View Mode</span>
                        <div className="vibe-tools-row">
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
                              className="vibe-btn vibe-btn-sm"
                              onClick={onResetToRoots}
                              title="Reset canvas back to root entrypoints (main & endpoints)"
                            >
                              <Sparkles size={13} color="#818cf8" aria-hidden="true" />
                              <span>Roots</span>
                            </button>
                          )}
                        </div>
                      </div>

                      {viewMode === "explorer" && breadcrumbs.length > 1 && (
                        <div className="vibe-tools-section">
                          <span className="vibe-tools-section-label">Active Branch</span>
                          <nav aria-label="Active branch breadcrumbs">
                            <ol
                              // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                              role="list"
                              className="vibe-semantic-list"
                              style={{
                                display: "flex",
                                alignItems: "center",
                                flexWrap: "wrap",
                                gap: "4px",
                                background: "rgba(15, 23, 42, 0.75)",
                                border: "1px solid rgba(255, 255, 255, 0.08)",
                                borderRadius: "6px",
                                padding: "4px 6px",
                                fontSize: "11px",
                              }}
                            >
                              {breadcrumbs.map((crumb, idx) => {
                                const isLast = idx === breadcrumbs.length - 1;
                                return (
                                  <li
                                    key={crumb.id}
                                    style={{
                                      display: "inline-flex",
                                      alignItems: "center",
                                      gap: "4px",
                                    }}
                                  >
                                    {idx > 0 && (
                                      <ChevronRight
                                        size={11}
                                        color="rgba(255, 255, 255, 0.4)"
                                        style={{ flexShrink: 0 }}
                                        aria-hidden="true"
                                      />
                                    )}
                                    <button
                                      type="button"
                                      aria-current={isLast ? "location" : undefined}
                                      onClick={() => onFocusNode?.(crumb.id)}
                                      style={{
                                        minWidth: "var(--target-min-size)",
                                        minHeight: "var(--target-min-size)",
                                        flexShrink: 0,
                                        background: isLast
                                          ? "rgba(99, 102, 241, 0.22)"
                                          : "transparent",
                                        border: isLast
                                          ? "1px solid rgba(99, 102, 241, 0.4)"
                                          : "none",
                                        color: isLast ? "#c7d2fe" : "#cbd5e1",
                                        borderRadius: "4px",
                                        padding: "2px 6px",
                                        cursor: "pointer",
                                        display: "inline-flex",
                                        alignItems: "center",
                                        gap: "4px",
                                        fontSize: "11px",
                                        fontWeight: isLast ? 600 : 400,
                                        maxWidth: "140px",
                                        overflow: "hidden",
                                        textOverflow: "ellipsis",
                                        whiteSpace: "nowrap",
                                      }}
                                      title={`Focus ${crumb.qualified_name || crumb.name}`}
                                    >
                                      <SymbolKindBadge kind={crumb.kind} size="xs" />
                                      <span
                                        style={{ overflow: "hidden", textOverflow: "ellipsis" }}
                                      >
                                        {crumb.name}
                                      </span>
                                    </button>
                                  </li>
                                );
                              })}
                            </ol>
                          </nav>
                        </div>
                      )}

                      <div className="vibe-tools-section">
                        <span className="vibe-tools-section-label">Agent & Acceleration</span>
                        <div className="vibe-tools-row">
                          <AgentRadarBadge
                            followAgent={followAgent}
                            onToggleFollow={onToggleFollowAgent}
                            lastAgentEvent={lastAgentEvent}
                          />

                          <ToggleButton
                            pressed={webGpuTurbo}
                            className={`vibe-btn ${webGpuTurbo ? "vibe-btn-primary" : ""}`}
                            onClick={() => onToggleWebGpuTurbo?.(!webGpuTurbo)}
                            title={MAP_ROOM_COPY.fastRenderingTooltip}
                            style={{
                              fontSize: "0.75rem",
                              borderColor: webGpuTurbo
                                ? "rgba(99, 102, 241, 0.8)"
                                : "var(--border-control)",
                              boxShadow: webGpuTurbo ? "0 0 10px rgba(99, 102, 241, 0.35)" : "none",
                            }}
                          >
                            <Sparkles
                              size={14}
                              aria-hidden="true"
                              style={{ color: webGpuTurbo ? "#c7d2fe" : "inherit" }}
                            />
                            <span>{MAP_ROOM_COPY.fastRenderingLabel}</span>
                          </ToggleButton>
                        </div>
                      </div>

                      <div className="vibe-tools-section">
                        <span className="vibe-tools-section-label">Graph Stats</span>
                        {statsChip}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </Disclosure>
          </>
        )}

        {workspaceMode !== "map" && statsChip}
      </div>

      {/* Active Tracepath Pill (kept visible when a trace is active for one-click clear) */}
      {workspaceMode === "map" && activeTrace?.found && (
        <div
          className="vibe-stat-chip"
          style={{
            background: "rgba(99, 102, 241, 0.2)",
            borderColor: "rgba(99, 102, 241, 0.45)",
            color: "#e0e7ff",
          }}
        >
          <span style={{ fontWeight: 600, color: "#a5b4fc" }}>Trace:</span>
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
          <span style={{ opacity: 0.85, fontSize: "0.6875rem" }}>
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
    </header>
  );
};
