import { Background, Controls, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "./App.css";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AccessibleTabPanel,
  AuthDialog,
  ErrorBoundary,
  getTabElementId,
  getTabPanelElementId,
  LiveAnnouncerProvider,
  SkipLink,
  useDocumentTitle,
} from "./components/ui";
import { DashboardView } from "./features/dashboard/components/DashboardView";
import { DocsWorkspaceView } from "./features/docs/components/DocsWorkspaceView";
import { CanvasAutoFitter } from "./features/map-room/components/CanvasAutoFitter";
import {
  AccessibleMiniMap,
  CanvasNavigationControls,
} from "./features/map-room/components/CanvasNavigationControls";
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
import {
  MapRoomLayoutProvider,
  useMapRoomLayout,
} from "./features/map-room/hooks/useMapRoomLayout";
import { API_URL, useMapRoomState } from "./features/map-room/hooks/useMapRoomState";
import type { ViewMode, WorkspaceMode } from "./features/map-room/types";
import type { RendererBackend } from "./features/map-room/utils/webgpuRenderer";
import { onAuthRequired, onAuthSuccess } from "./utils/apiAuth";

const WORKSPACE_TITLES: Record<WorkspaceMode, string> = {
  map: "VibeTrace: Map Room",
  dashboard: "VibeTrace: Quality Gate Dashboard",
  docs: "VibeTrace: Docs Workspace",
};

const nodeTypes = {
  vibeNode: VibeNode,
  packageNode: PackageNode,
  districtGroup: DistrictNode,
  fileGroup: FileGroupNode,
};

function MapRoomMainContainer({ children }: { children: React.ReactNode }) {
  const { cssVariables, isSidebarOpen, isInspectorOpen, canDockRightRail } = useMapRoomLayout();
  return (
    <main
      id="main-content"
      tabIndex={-1}
      aria-label="Architecture Map Room"
      className="map-room-main"
      data-sidebar-open={isSidebarOpen ? "true" : "false"}
      data-inspector-open={isInspectorOpen ? "true" : "false"}
      data-right-rail-mode={canDockRightRail ? "docked" : "stacked"}
      style={cssVariables}
    >
      {children}
    </main>
  );
}

export default function App() {
  const {
    nodes,
    edges,
    onNodesChange,
    onEdgesChange,
    onConnect,
    loading,
    error,
    hasLoaded,
    isEmptyDatabase,
    isFilterEmpty,
    clearError,
    resetMapRoom,
    resetFilters,
    filter,
    setFilter,
    activeFilters,
    toggleFilter,
    selectAllSymbols,
    resetSymbols,
    activeEdgeTypes,
    toggleEdgeType,
    selectAllConnections,
    resetConnections,
    showPrivate,
    setShowPrivate,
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
  const canvasContainerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    return () => {
      if (focusTimerRef.current) {
        clearTimeout(focusTimerRef.current);
      }
    };
  }, []);
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>("map");
  useDocumentTitle(WORKSPACE_TITLES[workspaceMode]);
  const [webGpuTurbo, setWebGpuTurbo] = useState(false);
  const [gpuBackend, setGpuBackend] = useState<RendererBackend>("canvas2d");
  const [gpuFps, setGpuFps] = useState(60);
  const [authRequired, setAuthRequired] = useState(false);

  useEffect(() => {
    const unsubscribeRequired = onAuthRequired(() => {
      setAuthRequired(true);
    });
    const unsubscribeSuccess = onAuthSuccess(() => {
      setAuthRequired(false);
      fetchGraph();
    });
    return () => {
      unsubscribeRequired();
      unsubscribeSuccess();
    };
  }, [fetchGraph]);

  const nodePositions = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>();
    for (const n of nodes) {
      map.set(n.id, n.position);
    }
    return map;
  }, [nodes]);

  const visibleConnectableNodes = useMemo(
    () =>
      nodes
        .filter((n) => n.type === "vibeNode")
        .map((n) => {
          const data = n.data as {
            label?: string;
            qualified_name?: string | null;
            kind?: string;
            file_path?: string;
          };
          return {
            id: n.id,
            name: String(data.label ?? n.id),
            qualified_name: data.qualified_name ?? null,
            kind: String(data.kind ?? "symbol"),
            file_path: data.file_path,
          };
        }),
    [nodes]
  );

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
        <SkipLink />
        <MapHeader
          apiUrl={API_URL}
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
          onToggleSidebar={() => setIsSidebarOpen((prev) => !prev)}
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
          <MapRoomLayoutProvider
            isSidebarOpen={isSidebarOpen}
            isInspectorOpen={Boolean(selectedElement)}
            onCloseInspector={() => setSelectedElement(null)}
          >
            <MapRoomMainContainer>
              <AccessibleTabPanel
                id={getTabPanelElementId("workspace", "map")}
                labelledBy={getTabElementId("workspace", "map")}
                className="map-room-tabpanel"
              >
                <ErrorBoundary scope="map-room" onReset={resetMapRoom}>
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
                    filter={filter}
                    activeFilters={activeFilters}
                    showPrivate={showPrivate}
                    onToggleNodeVisibility={onToggleNodeVisibility}
                    onFocusNode={onFocusNode}
                    onExpandNodeConnections={onExpandNodeConnections}
                    showAnonymous={showAnonymous}
                    onToggleAnonymous={setShowAnonymous}
                  />

                  <section
                    ref={canvasContainerRef}
                    aria-label="Architecture graph canvas"
                    // biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-pannable canvas region (WCAG 2.1.1)
                    tabIndex={0}
                    className="map-room-canvas-region"
                  >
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
                      nodesFocusable={!webGpuTurbo}
                      edgesFocusable={!webGpuTurbo}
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
                      <CanvasNavigationControls canvasContainerRef={canvasContainerRef} />
                      <AccessibleMiniMap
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

                      <CanvasAutoFitter layoutMode={layoutMode} nodeCount={nodes.length} />

                      <TracePathBar
                        apiUrl={API_URL}
                        nodes={rawGraphData.nodes}
                        activeTrace={activeTrace}
                        onTraceResult={handleTraceResult}
                        isSidebarOpen={isSidebarOpen}
                      />

                      <CodeInspectorDrawer
                        apiUrl={API_URL}
                        selectedElement={selectedElement}
                        rawNodes={rawGraphData.nodes}
                        rawEdges={rawGraphData.edges}
                        revealedNodeIds={revealedNodeIds}
                        visibleNodes={visibleConnectableNodes}
                        onConnect={onConnect}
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
                        onSelectAllSymbols={selectAllSymbols}
                        onResetSymbols={resetSymbols}
                        activeEdgeTypes={activeEdgeTypes}
                        onToggleEdgeType={toggleEdgeType}
                        onSelectAllConnections={selectAllConnections}
                        onResetConnections={resetConnections}
                        showPrivate={showPrivate}
                        onTogglePrivate={setShowPrivate}
                        onResetFilters={resetFilters}
                        layoutMode={layoutMode}
                        onLayoutModeChange={handleLayoutModeChange}
                        isSidebarOpen={isSidebarOpen}
                      />
                    </ReactFlow>
                  </section>

                  <StatusOverlays
                    loading={loading}
                    error={error}
                    nodeCount={nodes.length}
                    totalNodesCount={totalNodesCount || rawGraphData.nodes.length}
                    hasLoaded={hasLoaded}
                    isEmptyDatabase={isEmptyDatabase}
                    isFilterEmpty={isFilterEmpty}
                    apiUrl={API_URL}
                    isSidebarOpen={isSidebarOpen}
                    onRetry={() => fetchGraph()}
                    onResetFilters={resetFilters}
                    onOpenDocs={() => setWorkspaceMode("docs")}
                    onDismissError={clearError}
                  />
                </ErrorBoundary>
              </AccessibleTabPanel>
            </MapRoomMainContainer>
          </MapRoomLayoutProvider>
        )}
      </div>
      <AuthDialog isOpen={authRequired} apiUrl={API_URL} />
    </LiveAnnouncerProvider>
  );
}
