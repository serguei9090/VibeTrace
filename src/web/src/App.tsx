import { Background, Controls, MiniMap, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "./App.css";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AccessibleTabPanel,
  getTabElementId,
  getTabPanelElementId,
  LiveAnnouncerProvider,
} from "./components/ui";
import { DashboardView } from "./features/dashboard/components/DashboardView";
import { DocsWorkspaceView } from "./features/docs/components/DocsWorkspaceView";
import { CanvasAutoFitter } from "./features/map-room/components/CanvasAutoFitter";
import { CodeInspectorDrawer } from "./features/map-room/components/CodeInspectorDrawer";
import { FilterPanel } from "./features/map-room/components/FilterPanel";
import { MapHeader } from "./features/map-room/components/MapHeader";
import { DistrictNode } from "./features/map-room/components/nodes/DistrictNode";
import { FileGroupNode } from "./features/map-room/components/nodes/FileGroupNode";
import { PackageNode } from "./features/map-room/components/nodes/PackageNode";
import { VibeNode } from "./features/map-room/components/nodes/VibeNode";
import { StatusOverlays } from "./features/map-room/components/StatusOverlays";
import { TracePathBar } from "./features/map-room/components/TracePathBar";
import { TreeSidebar } from "./features/map-room/components/TreeSidebar";
import { WebGPUCanvas } from "./features/map-room/components/WebGPUCanvas";
import { API_URL, useMapRoomState } from "./features/map-room/hooks/useMapRoomState";
import type { ViewMode, WorkspaceMode } from "./features/map-room/types";
import type { RendererBackend } from "./features/map-room/utils/webgpuRenderer";

const nodeTypes = {
  vibeNode: VibeNode,
  packageNode: PackageNode,
  districtGroup: DistrictNode,
  fileGroup: FileGroupNode,
};

export default function App() {
  const {
    nodes,
    edges,
    onNodesChange,
    onEdgesChange,
    onConnect,
    loading,
    error,
    filter,
    setFilter,
    activeFilters,
    toggleFilter,
    activeEdgeTypes,
    toggleEdgeType,
    showPrivate,
    setShowPrivate,
    impactMode,
    handleImpactToggle,
    layoutMode,
    handleLayoutModeChange,
    viewMode,
    setViewMode,
    showAnonymous,
    setShowAnonymous,
    revealedNodeIds,
    isSidebarOpen,
    setIsSidebarOpen,
    onResetToRoots,
    onToggleNodeVisibility,
    onSelectEdge,
    onFocusNode,
    onExpandNodeConnections,
    onExpandCallees,
    onExpandCallers,
    lastUpdate,
    followAgent,
    setFollowAgent,
    lastAgentEvent,
    activeTrace,
    handleTraceResult,
    resetTrace,
    showTracePath,
    selectedElement,
    setSelectedElement,
    onNodeClick,
    onNodeDoubleClick,
    onEdgeClick,
    onPaneClick,
    rawGraphData,
    totalNodesCount,
    totalEdgesCount,
    fetchGraph,
  } = useMapRoomState();
  const focusTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sidebarId = useId();
  const sidebarTriggerRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    return () => {
      if (focusTimerRef.current) {
        clearTimeout(focusTimerRef.current);
      }
    };
  }, []);
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>("map");
  const [webGpuTurbo, setWebGpuTurbo] = useState(false);
  const [gpuBackend, setGpuBackend] = useState<RendererBackend>("canvas2d");
  const [gpuFps, setGpuFps] = useState(60);
  const [isFilterOpen, setIsFilterOpen] = useState(false);
  const [viewportWidth, setViewportWidth] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth : 1440
  );

  // Viewport width at or below which TreeSidebar + TracePathBar + a right-rail panel collide
  const isCompactViewport = viewportWidth <= 1280;
  const isInspectorOpen = Boolean(selectedElement);

  useEffect(() => {
    const handleResize = () => {
      setViewportWidth(window.innerWidth);
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  // Coordinate exclusive right-rail slot: opening CodeInspectorDrawer collapses FilterPanel
  // and collapses TreeSidebar on compact viewports / 200% zoom.
  useEffect(() => {
    if (isInspectorOpen) {
      setIsFilterOpen(false);
      if (isCompactViewport) {
        setIsSidebarOpen(false);
      }
    }
  }, [isInspectorOpen, isCompactViewport, setIsSidebarOpen]);

  // If viewport narrows/zooms while both TreeSidebar and a right-side panel are open,
  // collapse TreeSidebar to avoid overlapping TracePathBar.
  useEffect(() => {
    if (isCompactViewport && isSidebarOpen && (isInspectorOpen || isFilterOpen)) {
      setIsSidebarOpen(false);
    }
  }, [isCompactViewport, isSidebarOpen, isInspectorOpen, isFilterOpen, setIsSidebarOpen]);

  const handleFilterOpenChange = useCallback(
    (nextOpen: boolean) => {
      setIsFilterOpen(nextOpen);
      if (nextOpen) {
        setSelectedElement(null);
        if (isCompactViewport) {
          setIsSidebarOpen(false);
        }
      }
    },
    [isCompactViewport, setSelectedElement, setIsSidebarOpen]
  );

  const handleToggleSidebar = useCallback(() => {
    setIsSidebarOpen((prev) => {
      const nextOpen = !prev;
      if (nextOpen && isCompactViewport) {
        setSelectedElement(null);
        setIsFilterOpen(false);
      }
      return nextOpen;
    });
  }, [isCompactViewport, setIsSidebarOpen, setSelectedElement]);

  const rightOverlayWidth = useMemo(() => {
    if (isInspectorOpen) {
      return Math.min(430, Math.max(240, viewportWidth - 32)) + 28;
    }
    if (isFilterOpen) {
      return 220 + 28;
    }
    return 176 + 28;
  }, [isInspectorOpen, isFilterOpen, viewportWidth]);

  const nodePositions = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>();
    for (const n of nodes) {
      map.set(n.id, n.position);
    }
    return map;
  }, [nodes]);

  const handleViewModeChange = useCallback(
    (mode: ViewMode) => {
      setViewMode(mode);
      if (mode === "full") {
        setIsSidebarOpen(false);
      }
    },
    [setViewMode, setIsSidebarOpen]
  );

  const handleSwitchToMapAndFocus = useCallback(
    (nodeId: string) => {
      setWorkspaceMode("map");
      if (focusTimerRef.current) {
        clearTimeout(focusTimerRef.current);
      }
      focusTimerRef.current = setTimeout(() => {
        focusTimerRef.current = null;
        onFocusNode(nodeId);
      }, 60);
    },
    [onFocusNode]
  );

  return (
    <LiveAnnouncerProvider>
      <div className="graph-container">
        <MapHeader
          workspaceMode={workspaceMode}
          onWorkspaceModeChange={setWorkspaceMode}
          filter={filter}
          onFilterChange={setFilter}
          loading={loading}
          onRefresh={() => fetchGraph()}
          totalSymbols={totalNodesCount || rawGraphData.nodes.length}
          totalEdges={totalEdgesCount || rawGraphData.edges.length}
          visibleSymbols={
            nodes.filter((n) => n.type !== "districtGroup" && n.type !== "fileGroup").length
          }
          layoutMode={layoutMode}
          viewMode={viewMode}
          onViewModeChange={handleViewModeChange}
          onResetToRoots={onResetToRoots}
          isSidebarOpen={isSidebarOpen}
          onToggleSidebar={handleToggleSidebar}
          sidebarId={sidebarId}
          sidebarTriggerRef={sidebarTriggerRef}
          activeTrace={activeTrace}
          onResetTrace={resetTrace}
          lastUpdate={lastUpdate}
          followAgent={followAgent}
          onToggleFollowAgent={setFollowAgent}
          lastAgentEvent={lastAgentEvent}
          selectedElement={selectedElement}
          rawNodes={rawGraphData.nodes}
          rawEdges={rawGraphData.edges}
          revealedNodeIds={revealedNodeIds}
          onFocusNode={onFocusNode}
          webGpuTurbo={webGpuTurbo}
          onToggleWebGpuTurbo={setWebGpuTurbo}
          rendererMode={gpuBackend}
          liveFps={gpuFps}
        />

        {workspaceMode === "dashboard" && (
          <DashboardView
            apiUrl={API_URL}
            rawNodes={rawGraphData.nodes}
            onSwitchToMapAndFocus={handleSwitchToMapAndFocus}
          />
        )}

        {workspaceMode === "docs" && <DocsWorkspaceView apiUrl={API_URL} />}

        {workspaceMode === "map" && (
          <main
            aria-label="Architecture Map Room"
            style={{ width: "100%", height: "100%", position: "relative" }}
          >
            <AccessibleTabPanel
              id={getTabPanelElementId("workspace", "map")}
              labelledBy={getTabElementId("workspace", "map")}
              style={{ width: "100%", height: "100%", position: "relative" }}
            >
              <TreeSidebar
                id={sidebarId}
                apiUrl={API_URL}
                lastUpdate={lastUpdate}
                isOpen={isSidebarOpen}
                onClose={() => setIsSidebarOpen(false)}
                returnFocusRef={sidebarTriggerRef}
                rawNodes={rawGraphData.nodes}
                rawEdges={rawGraphData.edges}
                revealedNodeIds={revealedNodeIds}
                onToggleNodeVisibility={onToggleNodeVisibility}
                onFocusNode={onFocusNode}
                onExpandNodeConnections={onExpandNodeConnections}
                onResetToRoots={onResetToRoots}
                showAnonymous={showAnonymous}
                onToggleAnonymous={setShowAnonymous}
              />

              <ReactFlow
                nodes={nodes}
                edges={edges}
                nodeTypes={nodeTypes}
                onNodesChange={onNodesChange}
                onEdgesChange={onEdgesChange}
                onConnect={onConnect}
                onNodeClick={onNodeClick}
                onNodeDoubleClick={onNodeDoubleClick}
                onEdgeClick={onEdgeClick}
                onPaneClick={onPaneClick}
                fitView
                fitViewOptions={{ padding: 0.35 }}
                onlyRenderVisibleElements
                minZoom={0.05}
                maxZoom={2.0}
              >
                {webGpuTurbo && (
                  <WebGPUCanvas
                    rawNodes={rawGraphData.nodes}
                    rawEdges={rawGraphData.edges}
                    nodePositions={nodePositions}
                    activeTrace={activeTrace}
                    onSelectNode={(id) => onFocusNode(id)}
                    onRendererStatusChange={(backend, fps) => {
                      setGpuBackend(backend);
                      setGpuFps(fps);
                    }}
                  />
                )}
                <Controls />
                <MiniMap
                  nodeStrokeWidth={3}
                  zoomable
                  pannable
                  style={{
                    backgroundColor: "#0d0d10",
                    border: "1px solid rgba(99, 102, 241, 0.3)",
                    width: 220,
                    height: 160,
                    bottom: 20,
                    right: 20,
                  }}
                  nodeColor={(n: { data?: { kind?: string } }) => {
                    if (n.data?.kind === "class") return "#a855f7";
                    if (n.data?.kind === "interface") return "#10b981";
                    if (n.data?.kind === "endpoint") return "#f59e0b";
                    return "#6366f1";
                  }}
                  maskColor="rgba(0, 0, 0, 0.7)"
                />
                <Background color="#1a1b23" gap={20} size={1} />

                <StatusOverlays loading={loading} error={error} onRetry={() => fetchGraph()} />
                <CanvasAutoFitter layoutMode={layoutMode} nodeCount={nodes.length} />

                <TracePathBar
                  apiUrl={API_URL}
                  nodes={rawGraphData.nodes}
                  activeTrace={activeTrace}
                  onTraceResult={handleTraceResult}
                  isSidebarOpen={isSidebarOpen}
                  rightOverlayWidth={rightOverlayWidth}
                />

                <CodeInspectorDrawer
                  apiUrl={API_URL}
                  selectedElement={selectedElement}
                  rawNodes={rawGraphData.nodes}
                  rawEdges={rawGraphData.edges}
                  revealedNodeIds={revealedNodeIds}
                  onClose={() => setSelectedElement(null)}
                  onFocusNode={onFocusNode}
                  onSelectEdge={onSelectEdge}
                  onExpandCallees={onExpandCallees}
                  onExpandCallers={onExpandCallers}
                  onExpandNodeConnections={onExpandNodeConnections}
                  onShowTracePath={showTracePath}
                  fallbackFocusRef={sidebarTriggerRef}
                />

                <FilterPanel
                  activeFilters={activeFilters}
                  onToggleFilter={toggleFilter}
                  activeEdgeTypes={activeEdgeTypes}
                  onToggleEdgeType={toggleEdgeType}
                  showPrivate={showPrivate}
                  onTogglePrivate={setShowPrivate}
                  impactMode={impactMode}
                  onToggleImpact={handleImpactToggle}
                  layoutMode={layoutMode}
                  onLayoutModeChange={handleLayoutModeChange}
                  isSidebarOpen={isSidebarOpen}
                  isOpen={isFilterOpen}
                  onOpenChange={handleFilterOpenChange}
                />
              </ReactFlow>
            </AccessibleTabPanel>
          </main>
        )}
      </div>
    </LiveAnnouncerProvider>
  );
}
