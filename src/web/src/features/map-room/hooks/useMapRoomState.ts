import {
  addEdge,
  type Connection,
  type Edge,
  type Node,
  useEdgesState,
  useNodesState,
} from "@xyflow/react";
import axios from "axios";
import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ALL_CONNECTION_TYPES,
  ALL_SYMBOL_KINDS,
  type GraphData,
  type LayoutMode,
  type NodeNeighborsResponse,
  type PackageGraphResponse,
  type RawGraphEdge,
  type RawGraphNode,
  type SecurityAuditReportUI,
  type SecurityFindingUI,
  type SelectedElement,
  type TracePathResponse,
  type ViewMode,
} from "../types";
import { getLayoutedElements, layoutPackageGraph } from "../utils/elkLayout";
import { computeSliceSignature, mergeGraphEdges, mergeGraphNodes } from "../utils/graphSlice";
import {
  buildFlowElements,
  computeSelectionHighlights,
  getConnectedComponent,
} from "../utils/graphTraversal";
import {
  buildPackageGraph,
  buildPackageGraphFromSummary,
  normalizeDirPath,
} from "../utils/packageGraph";
import {
  calculateUnrevealedNeighbors,
  findRootEntryPoints,
  isAnonymousSymbol,
} from "../utils/treeHierarchy";
import { useVibeSync } from "./useVibeSync";

const isBrowser = typeof window !== "undefined";
const isViteDev = isBrowser && (window.location.port === "5173" || window.location.port === "3000");

export const API_URL =
  isViteDev || !isBrowser
    ? "http://localhost:8000"
    : `${window.location.protocol}//${window.location.host}`;

export const WS_URL =
  isViteDev || !isBrowser
    ? "ws://localhost:8000/ws"
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}/ws`;

const initialNodes: Node[] = [];
const initialEdges: Edge[] = [];
const DEFAULT_ACTIVE_FILTERS = new Set<string>(ALL_SYMBOL_KINDS);
const DEFAULT_EDGE_TYPES = new Set<string>(ALL_CONNECTION_TYPES);

export function useMapRoomState() {
  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isEmptyDatabase, setIsEmptyDatabase] = useState(false);
  const [isFilterEmpty, setIsFilterEmpty] = useState(false);

  const [filter, setFilter] = useState("");
  const [activeFilters, setActiveFilters] = useState<Set<string>>(DEFAULT_ACTIVE_FILTERS);
  const [activeEdgeTypes, setActiveEdgeTypes] = useState<Set<string>>(DEFAULT_EDGE_TYPES);
  const [showPrivate, setShowPrivate] = useState(true);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>("map");
  const impactMode = layoutMode === "impact";
  const [viewMode, setViewMode] = useState<ViewMode>("explorer");
  const [showAnonymous, setShowAnonymous] = useState(false);
  const [revealedNodeIds, setRevealedNodeIds] = useState<Set<string>>(new Set());
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [lastUpdate, setLastUpdate] = useState<string>("");

  const [followAgent, setFollowAgent] = useState(true);
  const [activeTrace, setActiveTrace] = useState<TracePathResponse | null>(null);

  const fetchGraphRef = useRef<(silent?: boolean) => void>(() => {});
  const { lastAgentEvent } = useVibeSync({
    wsUrl: WS_URL,
    onRefresh: useCallback(() => fetchGraphRef.current(true), []),
  });

  const rawData = useRef<GraphData>({ nodes: [], edges: [] });
  const [rawGraphData, setRawGraphData] = useState<GraphData>({ nodes: [], edges: [] });
  const [totalNodesCount, setTotalNodesCount] = useState<number>(0);
  const [totalEdgesCount, setTotalEdgesCount] = useState<number>(0);
  const packageSummaryRef = useRef<PackageGraphResponse | null>(null);
  const [packageSummaryVersion, setPackageSummaryVersion] = useState<number>(0);
  const securityFindings = useRef<SecurityFindingUI[]>([]);
  const [selectedElement, setSelectedElement] = useState<SelectedElement | null>(null);
  const cachedLayout = useRef<{
    key: string;
    nodes: Node[];
    edges: Edge[];
  } | null>(null);
  const layoutRequestIdRef = useRef<number>(0);

  const revealedNodeIdsRef = useRef<Set<string>>(revealedNodeIds);
  revealedNodeIdsRef.current = revealedNodeIds;
  const viewModeRef = useRef<ViewMode>(viewMode);
  viewModeRef.current = viewMode;
  const showAnonymousRef = useRef<boolean>(showAnonymous);
  showAnonymousRef.current = showAnonymous;
  const didFetchSecurityRef = useRef<boolean>(false);

  const syncRawGraphState = useCallback((nextNodes: RawGraphNode[], nextEdges: RawGraphEdge[]) => {
    const nextData: GraphData = {
      ...rawData.current,
      nodes: nextNodes,
      edges: nextEdges,
    };
    rawData.current = nextData;
    setRawGraphData(nextData);
  }, []);

  const handleLayoutModeChange = useCallback((mode: LayoutMode) => {
    setLayoutMode(mode);
  }, []);

  const handleTraceResult = useCallback(
    (res: TracePathResponse | null) => {
      setActiveTrace(res);
      if (res?.found) {
        setLayoutMode("trace");
        // Merge traced hop nodes & edges into client state so bounded slices can render full traces
        const traceNodes: RawGraphNode[] = [];
        const traceEdges: RawGraphEdge[] = [];
        const allHops = res.paths ? res.paths.flat() : res.hops;
        for (const hop of allHops) {
          for (const hopNode of [hop.from_node, hop.to_node]) {
            traceNodes.push({
              id: hopNode.id,
              name: hopNode.name,
              qualified_name: hopNode.qualified_name,
              kind: hopNode.kind,
              file_path: hopNode.file_path,
              start_line: hopNode.start_line ?? 1,
              end_line: hopNode.end_line ?? hopNode.start_line ?? 1,
              signature: hopNode.signature,
            });
          }
          traceEdges.push({
            from_node_id: hop.from_node.id,
            to_node_id: hop.to_node.id,
            relation_type: hop.relation_type,
            call_line: hop.call_line,
          });
        }
        if (traceNodes.length > 0 || traceEdges.length > 0) {
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, traceNodes);
          const mergedEdges = mergeGraphEdges(rawData.current.edges, traceEdges);
          syncRawGraphState(mergedNodes, mergedEdges);
        }
        // Auto-reveal nodes in trace
        setRevealedNodeIds((prev) => new Set([...prev, ...res.node_ids]));
      } else if (!res) {
        setLayoutMode("map");
      }
    },
    [syncRawGraphState]
  );

  const showTracePath = useCallback(
    async (from: string, to: string) => {
      if (!from || !to) return;
      try {
        const res = await axios.get<TracePathResponse>(`${API_URL}/api/trace`, {
          params: { from_symbol: from, to_symbol: to, max_depth: 8, detect_splits: true },
        });
        handleTraceResult(res.data);
      } catch (err) {
        console.error("Failed to load taint path trace", err);
      }
    },
    [handleTraceResult]
  );

  const resetTrace = useCallback(() => {
    setActiveTrace(null);
    setLayoutMode("map");
  }, []);

  const fetchPackageSummary = useCallback(
    async (silent = false) => {
      if (!silent && !packageSummaryRef.current) {
        setLoading(true);
      }
      setError(null);
      try {
        const res = await axios.get<PackageGraphResponse>(`${API_URL}/api/graph`, {
          params: { mode: "packages" },
        });
        if (res.data?.packages) {
          packageSummaryRef.current = res.data;
          setHasLoaded(true);
          setTotalNodesCount(res.data.total_nodes);
          setTotalEdgesCount(res.data.total_edges);
          const isEmpty = (res.data.total_nodes ?? 0) === 0;
          setIsEmptyDatabase(isEmpty);
          if (isEmpty) {
            setNodes([]);
            setEdges([]);
            setIsFilterEmpty(false);
          }
          setPackageSummaryVersion((v) => v + 1);
          setLastUpdate(new Date().toLocaleTimeString());
        }
      } catch (err) {
        console.error("Failed to fetch package graph summary", err);
        setError(err instanceof Error ? err.message : "Failed to fetch package graph");
      } finally {
        setLoading(false);
      }
    },
    [setNodes, setEdges]
  );

  const handleViewModeChange = useCallback(
    (mode: ViewMode) => {
      setViewMode(mode);
      cachedLayout.current = null;
      if (mode === "full") {
        void fetchPackageSummary();
      }
    },
    [fetchPackageSummary]
  );

  const onResetToRoots = useCallback(async () => {
    setSelectedElement(null);
    cachedLayout.current = null;
    try {
      const res = await axios.get<GraphData>(`${API_URL}/api/graph`, {
        params: { mode: "roots", show_anonymous: showAnonymousRef.current },
      });
      if (res.data?.nodes) {
        rawData.current = res.data;
        setRawGraphData(res.data);
        setTotalNodesCount(res.data.total_nodes ?? res.data.nodes.length);
        setTotalEdgesCount(res.data.total_edges ?? res.data.edges.length);
        const rootIds = res.data.root_node_ids ?? res.data.nodes.map((n) => n.id);
        setRevealedNodeIds(new Set(rootIds));
        return;
      }
    } catch {
      // Fallback to local memory graph if offline
    }
    const roots = findRootEntryPoints(
      rawData.current.nodes,
      rawData.current.edges,
      showAnonymousRef.current
    );
    setRevealedNodeIds(new Set(roots));
  }, []);

  const onSelectNode = useCallback((nodeId: string) => {
    setSelectedElement((prev) =>
      prev?.type === "node" && prev.id === nodeId ? null : { id: nodeId, type: "node" }
    );
  }, []);

  const onSelectEdge = useCallback((edgeId: string) => {
    setSelectedElement((prev) =>
      prev?.type === "edge" && prev.id === edgeId ? null : { id: edgeId, type: "edge" }
    );
  }, []);

  const ensureNodeLoaded = useCallback(
    async (nodeId: string) => {
      if (rawData.current.nodes.some((n) => n.id === nodeId)) {
        return;
      }
      try {
        const res = await axios.get<NodeNeighborsResponse>(
          `${API_URL}/api/node/${encodeURIComponent(nodeId)}/neighbors`,
          { params: { direction: "both" } }
        );
        if (res.data?.center_node) {
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, [
            res.data.center_node,
            ...(res.data.nodes || []),
          ]);
          const mergedEdges = mergeGraphEdges(rawData.current.edges, res.data.edges || []);
          syncRawGraphState(mergedNodes, mergedEdges);
        }
      } catch {
        // Ignore if offline
      }
    },
    [syncRawGraphState]
  );

  const onToggleNodeVisibility = useCallback(
    (nodeId: string) => {
      const willReveal = !revealedNodeIdsRef.current.has(nodeId);
      if (willReveal && !rawData.current.nodes.some((n) => n.id === nodeId)) {
        void ensureNodeLoaded(nodeId).then(() => {
          setRevealedNodeIds((prev) => new Set([...prev, nodeId]));
          cachedLayout.current = null;
        });
        return;
      }
      setRevealedNodeIds((prev) => {
        const next = new Set(prev);
        if (next.has(nodeId)) next.delete(nodeId);
        else next.add(nodeId);
        return next;
      });
      cachedLayout.current = null;
    },
    [ensureNodeLoaded]
  );

  const onFocusNode = useCallback(
    (nodeId: string) => {
      const revealAndSelect = () => {
        setRevealedNodeIds((prev) => new Set([...prev, nodeId]));
        setSelectedElement({ id: nodeId, type: "node" });
        cachedLayout.current = null;
      };
      if (!rawData.current.nodes.some((n) => n.id === nodeId)) {
        void ensureNodeLoaded(nodeId).then(revealAndSelect);
        return;
      }
      revealAndSelect();
    },
    [ensureNodeLoaded]
  );

  const onExpandNodeConnections = useCallback(
    async (nodeId: string) => {
      try {
        const res = await axios.get<NodeNeighborsResponse>(
          `${API_URL}/api/node/${encodeURIComponent(nodeId)}/neighbors`,
          { params: { direction: "both" } }
        );
        if (res.data?.nodes) {
          const incomingNodes = res.data.center_node
            ? [res.data.center_node, ...res.data.nodes]
            : res.data.nodes;
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, incomingNodes);
          const mergedEdges = mergeGraphEdges(rawData.current.edges, res.data.edges || []);
          syncRawGraphState(mergedNodes, mergedEdges);
          const newIds = res.data.nodes.map((n) => n.id);
          setRevealedNodeIds((prev) => {
            const activeBranch = getConnectedComponent(nodeId, prev, rawData.current.edges);
            return new Set([...activeBranch, nodeId, ...newIds]);
          });
          cachedLayout.current = null;
          return;
        }
      } catch {
        // Fallback to local memory graph if offline
      }

      const edges = rawData.current.edges;
      const neighborIds: string[] = [];
      for (const e of edges) {
        if (e.relation_type === "defines") continue;
        if (e.from_node_id === nodeId) neighborIds.push(e.to_node_id);
        if (e.to_node_id === nodeId) neighborIds.push(e.from_node_id);
      }
      setRevealedNodeIds((prev) => {
        const activeBranch = getConnectedComponent(nodeId, prev, rawData.current.edges);
        return new Set([...activeBranch, nodeId, ...neighborIds]);
      });
      cachedLayout.current = null;
    },
    [syncRawGraphState]
  );

  const onExpandCallees = useCallback(
    async (nodeId: string) => {
      try {
        const res = await axios.get<NodeNeighborsResponse>(
          `${API_URL}/api/node/${encodeURIComponent(nodeId)}/neighbors?direction=down`
        );
        if (res.data?.nodes && res.data.nodes.length > 0) {
          const incomingNodes = res.data.center_node
            ? [res.data.center_node, ...res.data.nodes]
            : res.data.nodes;
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, incomingNodes);
          const mergedEdges = mergeGraphEdges(rawData.current.edges, res.data.edges || []);
          syncRawGraphState(mergedNodes, mergedEdges);
          const newIds = res.data.nodes.map((n) => n.id);
          setRevealedNodeIds((prev) => {
            const activeBranch = getConnectedComponent(nodeId, prev, rawData.current.edges);
            return new Set([...activeBranch, nodeId, ...newIds]);
          });
          cachedLayout.current = null;
          return;
        }
      } catch {
        // Fallback to local memory graph if offline or error
      }

      const calleeIds = rawData.current.edges
        .filter((e) => e.from_node_id === nodeId && e.relation_type !== "defines")
        .map((e) => e.to_node_id);
      if (calleeIds.length > 0) {
        setRevealedNodeIds((prev) => {
          const activeBranch = getConnectedComponent(nodeId, prev, rawData.current.edges);
          return new Set([...activeBranch, ...calleeIds]);
        });
        cachedLayout.current = null;
      }
    },
    [syncRawGraphState]
  );

  const onExpandCallers = useCallback(
    async (nodeId: string) => {
      try {
        const res = await axios.get<NodeNeighborsResponse>(
          `${API_URL}/api/node/${encodeURIComponent(nodeId)}/neighbors?direction=up`
        );
        if (res.data?.nodes && res.data.nodes.length > 0) {
          const incomingNodes = res.data.center_node
            ? [res.data.center_node, ...res.data.nodes]
            : res.data.nodes;
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, incomingNodes);
          const mergedEdges = mergeGraphEdges(rawData.current.edges, res.data.edges || []);
          syncRawGraphState(mergedNodes, mergedEdges);
          const newIds = res.data.nodes.map((n) => n.id);
          setRevealedNodeIds((prev) => {
            const activeBranch = getConnectedComponent(nodeId, prev, rawData.current.edges);
            return new Set([...activeBranch, nodeId, ...newIds]);
          });
          cachedLayout.current = null;
          return;
        }
      } catch {
        // Fallback to local memory graph
      }

      const callerIds = rawData.current.edges
        .filter((e) => e.to_node_id === nodeId && e.relation_type !== "defines")
        .map((e) => e.from_node_id);
      if (callerIds.length > 0) {
        setRevealedNodeIds((prev) => {
          const activeBranch = getConnectedComponent(nodeId, prev, rawData.current.edges);
          return new Set([...activeBranch, ...callerIds]);
        });
        cachedLayout.current = null;
      }
    },
    [syncRawGraphState]
  );

  const onExplorePackage = useCallback(
    async (dirPath: string) => {
      try {
        const res = await axios.get<GraphData>(`${API_URL}/api/graph`, {
          params: {
            file_path: dirPath === "root" ? undefined : dirPath,
            include_docstring: false,
          },
        });
        if (res.data?.nodes && res.data.nodes.length > 0) {
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, res.data.nodes);
          const mergedEdges = mergeGraphEdges(rawData.current.edges, res.data.edges || []);
          syncRawGraphState(mergedNodes, mergedEdges);
          const pkgSymbols = res.data.nodes.filter((n) => {
            const dir = normalizeDirPath(n.file_path);
            return dir === dirPath || dir.startsWith(`${dirPath}/`);
          });
          const pool = pkgSymbols.length > 0 ? pkgSymbols : res.data.nodes;
          const endpoints = pool.filter((n) => n.kind === "endpoint");
          const targets =
            endpoints.length > 0 ? endpoints.map((n) => n.id) : pool.slice(0, 8).map((n) => n.id);
          setRevealedNodeIds(new Set(targets));
          setSelectedElement(null);
          setViewMode("explorer");
          cachedLayout.current = null;
          return;
        }
      } catch {
        // Fallback to local memory graph
      }

      const pkgSymbols = rawData.current.nodes.filter((n) => {
        const dir = normalizeDirPath(n.file_path);
        return dir === dirPath || dir.startsWith(`${dirPath}/`);
      });

      if (pkgSymbols.length > 0) {
        const endpoints = pkgSymbols.filter((n) => n.kind === "endpoint");
        const targets =
          endpoints.length > 0
            ? endpoints.map((n) => n.id)
            : pkgSymbols.slice(0, 8).map((n) => n.id);
        setRevealedNodeIds(new Set(targets));
        setSelectedElement(null);
        setViewMode("explorer");
        cachedLayout.current = null;
      }
    },
    [syncRawGraphState]
  );

  const applyLayoutAndFilters = useCallback(async () => {
    const requestId = ++layoutRequestIdRef.current;
    const { nodes: rawNodes, edges: rawEdges } = rawData.current;
    if (rawNodes.length === 0) {
      setNodes([]);
      setEdges([]);
      setIsFilterEmpty(false);
      return;
    }

    // Macro Full Map: Fast, Clustered Package Architecture Graph (Option 1)
    if (viewMode === "full") {
      const summary = packageSummaryRef.current;
      const { packageNodes, packageEdges } =
        summary && summary.packages.length > 0
          ? buildPackageGraphFromSummary(summary.packages, summary.package_edges, onExplorePackage)
          : buildPackageGraph(rawNodes, rawEdges, onExplorePackage);

      const layoutKey = `pkg_${viewMode}_${packageSummaryVersion}_${packageNodes.length}_${packageEdges.length}`;
      if (cachedLayout.current && cachedLayout.current.key === layoutKey) {
        return;
      }

      try {
        const { nodes: layoutNodes, edges: layoutEdges } = await layoutPackageGraph(
          packageNodes,
          packageEdges
        );
        if (layoutRequestIdRef.current !== requestId) {
          return;
        }
        if (layoutNodes && layoutNodes.length > 0) {
          cachedLayout.current = {
            key: layoutKey,
            nodes: layoutNodes,
            edges: layoutEdges,
          };
          setNodes(layoutNodes);
          setEdges(layoutEdges);
        }
      } catch (err) {
        console.error("Package Layout Error:", err);
      }
      return;
    }

    // Filter out anonymous closures unless explicitly requested
    const nonAnonNodes = showAnonymous ? rawNodes : rawNodes.filter((n) => !isAnonymousSymbol(n));

    // Explorer mode limits visible nodes to revealed set + active filters
    let targetCandidateNodes = nonAnonNodes;
    if (viewMode === "explorer") {
      const term = filter.trim().toLowerCase();
      targetCandidateNodes = nonAnonNodes.filter((n) => {
        if (revealedNodeIds.has(n.id)) return true;
        if (
          term &&
          (n.name.toLowerCase().includes(term) ||
            (n.qualified_name?.toLowerCase().includes(term) ?? false))
        ) {
          return true;
        }
        if (activeTrace?.node_ids.includes(n.id)) return true;
        if (followAgent && lastAgentEvent?.node_ids.includes(n.id)) return true;
        return false;
      });
    }

    const filteredNodes = targetCandidateNodes.filter((n) => {
      const typeMatch = activeFilters.has(n.kind);
      const visibilityMatch = showPrivate || n.visibility !== "private";
      return typeMatch && visibilityMatch;
    });

    const visibleNodeIds = new Set(filteredNodes.map((n) => n.id));
    const filteredEdges = rawEdges.filter(
      (e) => visibleNodeIds.has(e.from_node_id) && visibleNodeIds.has(e.to_node_id)
    );

    const agentNodeIds = followAgent && lastAgentEvent ? lastAgentEvent.node_ids : [];
    const highlights = computeSelectionHighlights(
      selectedElement,
      filteredEdges,
      impactMode,
      activeTrace,
      agentNodeIds
    );

    const hasActiveHighlight =
      Boolean(selectedElement) ||
      Boolean(activeTrace?.found) ||
      (followAgent && agentNodeIds.length > 0);

    const { flowNodes, flowEdges } = buildFlowElements(
      filteredNodes,
      filteredEdges,
      filter.toLowerCase(),
      hasActiveHighlight,
      selectedElement,
      impactMode,
      layoutMode,
      highlights,
      activeEdgeTypes,
      activeTrace
    );

    // Compute unrevealed neighbor counts for progressive disclosure
    const neighborMap = calculateUnrevealedNeighbors(
      nonAnonNodes,
      rawEdges,
      visibleNodeIds,
      showAnonymous
    );

    // Enrich flow nodes with on-demand expansion triggers and callbacks
    const interactiveNodes = flowNodes.map((fn) => {
      const info = neighborMap.get(fn.id);
      const d = fn.data as { file_path?: string; start_line?: number; end_line?: number };
      const SEV_RANK = ["LOW", "MEDIUM", "HIGH", "CRITICAL"] as const;
      let secRank = -1;
      for (const f of securityFindings.current) {
        if (
          f.file_path.replace(/\\/g, "/") === (d.file_path ?? "").replace(/\\/g, "/") &&
          f.start_line <= (d.end_line ?? 0) &&
          f.end_line >= (d.start_line ?? 0)
        ) {
          secRank = Math.max(secRank, SEV_RANK.indexOf(f.severity as (typeof SEV_RANK)[number]));
        }
      }
      return {
        ...fn,
        data: {
          ...fn.data,
          id: fn.id,
          securityBadge: secRank >= 0 ? SEV_RANK[secRank] : undefined,
          viewMode,
          unrevealedCallees: info?.unrevealedCallees || 0,
          unrevealedCallers: info?.unrevealedCallers || 0,
          onSelectNode,
          onExpandCallees: onExpandCallees,
          onExpandCallers: onExpandCallers,
          onCollapseNode: (id: string) => {
            setRevealedNodeIds((prev) => {
              const next = new Set(prev);
              next.delete(id);
              return next;
            });
            cachedLayout.current = null;
          },
        },
      };
    });

    const layoutKey = `${layoutMode}_${viewMode}_${showAnonymous}_${showPrivate}_${Array.from(activeFilters).sort().join(",")}_${Array.from(activeEdgeTypes).sort().join(",")}_${filteredNodes.length}_${filteredEdges.length}_${revealedNodeIds.size}`;

    if (interactiveNodes.length === 0) {
      cachedLayout.current = {
        key: layoutKey,
        nodes: [],
        edges: [],
      };
      setNodes([]);
      setEdges([]);
      setIsFilterEmpty(true);
      return;
    }

    setIsFilterEmpty(false);

    if (cachedLayout.current && cachedLayout.current.key === layoutKey) {
      const flowNodeMap = new Map(interactiveNodes.map((fn) => [fn.id, fn]));
      const updatedNodes = cachedLayout.current.nodes.map((n) => {
        const symbolUpdate = flowNodeMap.get(n.id);
        if (symbolUpdate) {
          return {
            ...n,
            data: symbolUpdate.data,
            className: symbolUpdate.className,
            style: { ...n.style, ...symbolUpdate.style },
          };
        }
        return n;
      });
      setNodes(updatedNodes);
      setEdges(flowEdges);
      return;
    }

    try {
      const { nodes: layoutNodes, edges: layoutEdges } = await getLayoutedElements(
        interactiveNodes,
        flowEdges,
        {
          mode: layoutMode,
          viewMode,
          traceStepMap: highlights.traceStepMap,
          impactDepthMap: highlights.impactDepthMap,
        }
      );
      if (layoutRequestIdRef.current !== requestId) {
        return;
      }
      if (layoutNodes && layoutNodes.length > 0) {
        cachedLayout.current = {
          key: layoutKey,
          nodes: layoutNodes,
          edges: layoutEdges,
        };
        setNodes(layoutNodes);
        setEdges(layoutEdges);
      }
    } catch (layoutError) {
      console.error("Layout Error:", layoutError);
      setError("Layout failed (ELK error). Check console.");
    }
  }, [
    activeFilters,
    activeEdgeTypes,
    showPrivate,
    impactMode,
    layoutMode,
    viewMode,
    showAnonymous,
    revealedNodeIds,
    filter,
    selectedElement,
    activeTrace,
    followAgent,
    lastAgentEvent,
    setNodes,
    setEdges,
    onSelectNode,
    onExpandCallees,
    onExpandCallers,
    onExplorePackage,
    packageSummaryVersion,
  ]);

  const fetchGraph = useCallback(
    async (silent = false) => {
      if (viewModeRef.current === "full") {
        await fetchPackageSummary(silent);
        return;
      }

      if (!silent || rawData.current.nodes.length === 0) {
        setLoading(true);
      }
      setError(null);
      try {
        const activeRevealed = Array.from(revealedNodeIdsRef.current);
        const isSliceRefresh = activeRevealed.length > 0;
        const params = isSliceRefresh
          ? {
              mode: "slice",
              node_ids: activeRevealed.join(","),
              show_anonymous: showAnonymousRef.current,
            }
          : {
              mode: "roots",
              show_anonymous: showAnonymousRef.current,
            };

        let res = await axios.get<GraphData>(`${API_URL}/api/graph`, { params });
        if (!res.data?.nodes) {
          setError("Invalid data format received from API");
          return;
        }

        // If all previously revealed nodes were deleted on disk while repo still has symbols, re-seed roots
        if (isSliceRefresh && res.data.nodes.length === 0 && (res.data.total_nodes ?? 0) > 0) {
          res = await axios.get<GraphData>(`${API_URL}/api/graph`, {
            params: { mode: "roots", show_anonymous: showAnonymousRef.current },
          });
          if (!res.data?.nodes) {
            setError("Invalid data format received from API");
            return;
          }
          rawData.current = res.data;
          setRawGraphData(res.data);
          setTotalNodesCount(res.data.total_nodes ?? res.data.nodes.length);
          setTotalEdgesCount(res.data.total_edges ?? res.data.edges.length);
          cachedLayout.current = null;
          setLastUpdate(new Date().toLocaleTimeString());
          const fallbackRoots = res.data.root_node_ids ?? res.data.nodes.map((n) => n.id);
          setRevealedNodeIds(new Set(fallbackRoots));
          return;
        }

        const prevSig = computeSliceSignature(rawData.current.nodes, rawData.current.edges);
        const nextSig = computeSliceSignature(res.data.nodes, res.data.edges);
        const structureChanged = !isSliceRefresh || prevSig !== nextSig;

        // Preserve any already-fetched docstrings on matching nodes
        const prevDocstrings = new Map(
          rawData.current.nodes
            .filter((n) => n.docstring !== undefined)
            .map((n) => [n.id, n.docstring])
        );
        const hydratedNodes = res.data.nodes.map((n) =>
          n.docstring === undefined && prevDocstrings.has(n.id)
            ? { ...n, docstring: prevDocstrings.get(n.id) }
            : n
        );
        const hydratedData: GraphData = { ...res.data, nodes: hydratedNodes };

        rawData.current = hydratedData;
        setRawGraphData(hydratedData);
        setTotalNodesCount(res.data.total_nodes ?? res.data.nodes.length);
        setTotalEdgesCount(res.data.total_edges ?? res.data.edges.length);
        if (structureChanged) {
          cachedLayout.current = null;
        }
        setLastUpdate(new Date().toLocaleTimeString());

        // Seed initial roots on first load
        if (!isSliceRefresh) {
          const roots =
            res.data.root_node_ids && res.data.root_node_ids.length > 0
              ? res.data.root_node_ids
              : findRootEntryPoints(res.data.nodes, res.data.edges, showAnonymousRef.current);
          setRevealedNodeIds(new Set(roots));
        }

        setHasLoaded(true);
        const totalCount = res.data.total_nodes ?? res.data.nodes.length;
        setIsEmptyDatabase(totalCount === 0);

        if (totalCount === 0) {
          setNodes([]);
          setEdges([]);
          setIsFilterEmpty(false);
        }

        // Fetch security badges asynchronously in the background without blocking graph render
        if (!silent || !didFetchSecurityRef.current) {
          didFetchSecurityRef.current = true;
          axios
            .get<SecurityAuditReportUI>(`${API_URL}/api/security/audit`, {
              params: { skip_deps: true },
            })
            .then((sec) => {
              securityFindings.current = sec.data.findings.filter((f) => f.status !== "APPROVED");
            })
            .catch(() => {
              securityFindings.current = [];
            });
        }
      } catch (err: unknown) {
        console.error("Failed to fetch graph", err);
        setError(err instanceof Error ? err.message : "Failed to fetch graph");
      } finally {
        setLoading(false);
      }
    },
    [fetchPackageSummary, setNodes, setEdges]
  );

  // Server-side symbol search in Explorer mode so search works across the entire repository
  useEffect(() => {
    if (viewMode !== "explorer") return;
    const term = filter.trim();
    if (term.length < 2) return;

    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const res = await axios.get<RawGraphNode[]>(`${API_URL}/api/search`, {
          params: { q: term, limit: 20 },
        });
        if (!cancelled && Array.isArray(res.data) && res.data.length > 0) {
          const mergedNodes = mergeGraphNodes(rawData.current.nodes, res.data);
          syncRawGraphState(mergedNodes, rawData.current.edges);
        }
      } catch {
        // Fallback to local in-memory filter
      }
    }, 200);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [filter, viewMode, syncRawGraphState]);

  fetchGraphRef.current = fetchGraph;

  useEffect(() => {
    applyLayoutAndFilters();
  }, [applyLayoutAndFilters]);

  useEffect(() => {
    fetchGraph();
  }, [fetchGraph]);

  const onConnect = useCallback(
    (params: Connection) => setEdges((eds) => addEdge(params, eds)),
    [setEdges]
  );

  const onNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      if (node.type === "vibeNode") {
        onSelectNode(node.id);
      }
    },
    [onSelectNode]
  );

  const onNodeDoubleClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      if (node.type === "packageNode") {
        const dirPath = (node.data as { label?: string })?.label;
        if (dirPath) {
          onExplorePackage(dirPath);
        }
        return;
      }
      if (node.type === "vibeNode") {
        onExpandCallees(node.id);
      }
    },
    [onExpandCallees, onExplorePackage]
  );

  const onEdgeClick = useCallback(
    (_: React.MouseEvent, edge: Edge) => {
      onSelectEdge(edge.id);
    },
    [onSelectEdge]
  );

  const onPaneClick = useCallback(() => {
    setSelectedElement(null);
  }, []);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const resetMapRoom = useCallback(() => {
    rawData.current = { nodes: [], edges: [] };
    revealedNodeIdsRef.current = new Set();
    setRawGraphData({ nodes: [], edges: [] });
    setNodes([]);
    setEdges([]);
    setRevealedNodeIds(new Set());
    setSelectedElement(null);
    setActiveTrace(null);
    setIsFilterEmpty(false);
    setError(null);
    cachedLayout.current = null;
    void fetchGraph();
  }, [fetchGraph, setNodes, setEdges]);

  const resetFilters = useCallback(() => {
    setFilter("");
    setActiveFilters(new Set(DEFAULT_ACTIVE_FILTERS));
    setActiveEdgeTypes(new Set(DEFAULT_EDGE_TYPES));
    setShowPrivate(true);
    setIsFilterEmpty(false);
    cachedLayout.current = null;
    if (revealedNodeIdsRef.current.size === 0 && rawData.current.nodes.length > 0) {
      void onResetToRoots();
    }
  }, [onResetToRoots]);

  const toggleFilter = useCallback((kind: string) => {
    setActiveFilters((prev) => {
      const newFilters = new Set(prev);
      if (newFilters.has(kind)) {
        newFilters.delete(kind);
      } else {
        newFilters.add(kind);
      }
      return newFilters;
    });
  }, []);

  const selectAllSymbols = useCallback(() => {
    setActiveFilters(new Set(ALL_SYMBOL_KINDS));
  }, []);

  const resetSymbols = useCallback(() => {
    setActiveFilters(new Set(DEFAULT_ACTIVE_FILTERS));
  }, []);

  const toggleEdgeType = useCallback((relType: string) => {
    setActiveEdgeTypes((prev) => {
      const newEdgeTypes = new Set(prev);
      if (newEdgeTypes.has(relType)) {
        newEdgeTypes.delete(relType);
      } else {
        newEdgeTypes.add(relType);
      }
      return newEdgeTypes;
    });
  }, []);

  const selectAllConnections = useCallback(() => {
    setActiveEdgeTypes(new Set(ALL_CONNECTION_TYPES));
  }, []);

  const resetConnections = useCallback(() => {
    setActiveEdgeTypes(new Set(DEFAULT_EDGE_TYPES));
  }, []);

  return {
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
    impactMode,
    layoutMode,
    handleLayoutModeChange,
    viewMode,
    setViewMode: handleViewModeChange,
    showAnonymous,
    setShowAnonymous,
    revealedNodeIds,
    isSidebarOpen,
    setIsSidebarOpen,
    onResetToRoots,
    onToggleNodeVisibility,
    onSelectNode,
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
    selectedElement,
    setSelectedElement,
    onNodeClick,
    onNodeDoubleClick,
    onEdgeClick,
    onPaneClick,
    rawData,
    rawGraphData,
    totalNodesCount,
    totalEdgesCount,
    fetchGraph,
    showTracePath,
  };
}
