import { useViewport } from "@xyflow/react";
import { Pause, Play } from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { ToggleButton, useAnnouncer } from "../../../components/ui";
import type { RawGraphEdge, RawGraphNode, TracePathResponse } from "../types";
import {
  type GPUEdgeData,
  type GPUNodeData,
  type RendererBackend,
  WebGPURenderer,
} from "../utils/webgpuRenderer";

interface WebGPUCanvasProps {
  rawNodes: RawGraphNode[];
  rawEdges: RawGraphEdge[];
  nodePositions?: Map<string, { x: number; y: number }>;
  activeTrace: TracePathResponse | null;
  onSelectNode?: (nodeId: string) => void;
  onRendererStatusChange?: (backend: RendererBackend, fps: number) => void;
}

const KIND_COLORS: Record<string, [number, number, number, number]> = {
  class: [0.658, 0.333, 0.968, 0.9], // #a855f7
  interface: [0.062, 0.725, 0.505, 0.9], // #10b981
  endpoint: [0.96, 0.619, 0.043, 0.9], // #f59e0b
  module: [0.231, 0.51, 0.964, 0.85], // #3b82f6
  function: [0.388, 0.4, 0.945, 0.85], // #6366f1
  method: [0.55, 0.45, 0.95, 0.85],
};

const DEFAULT_COLOR: [number, number, number, number] = [0.388, 0.4, 0.945, 0.8];
const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

function getPrefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia(REDUCED_MOTION_QUERY).matches;
}

export const WebGPUCanvas: React.FC<WebGPUCanvasProps> = ({
  rawNodes,
  rawEdges,
  nodePositions,
  activeTrace,
  onSelectNode,
  onRendererStatusChange,
}) => {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const rendererRef = useRef<WebGPURenderer | null>(null);
  const viewport = useViewport();
  const [hoveredNode, setHoveredNode] = useState<GPUNodeData | null>(null);
  const [focusedIndex, setFocusedIndex] = useState<number>(-1);
  const [dismissedNodeId, setDismissedNodeId] = useState<string | null>(null);
  const [prefersReducedMotion, setPrefersReducedMotion] =
    useState<boolean>(getPrefersReducedMotion);
  const [userPausedOverride, setUserPausedOverride] = useState<boolean | null>(null);
  const [renderTrigger, setRenderTrigger] = useState(0);
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isTooltipHoveredRef = useRef(false);
  const tooltipId = useId();
  const { announce } = useAnnouncer();

  const isAnimationPaused = userPausedOverride ?? prefersReducedMotion;
  const hasActiveTrace = Boolean(
    activeTrace && (activeTrace.found || (activeTrace.node_ids?.length ?? 0) > 0)
  );

  // Sync with OS prefers-reduced-motion media query (WCAG 2.2 SC 2.2.2)
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mediaQuery = window.matchMedia(REDUCED_MOTION_QUERY);
    setPrefersReducedMotion(mediaQuery.matches);
    const handleMotionPreferenceChange = (event: MediaQueryListEvent) => {
      setPrefersReducedMotion(event.matches);
      setUserPausedOverride(null);
    };
    mediaQuery.addEventListener("change", handleMotionPreferenceChange);
    return () => {
      mediaQuery.removeEventListener("change", handleMotionPreferenceChange);
    };
  }, []);

  const cancelHideTimer = useCallback(() => {
    if (hideTimerRef.current !== null) {
      clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  }, []);

  const scheduleHideHover = useCallback(() => {
    if (hideTimerRef.current !== null) return;
    hideTimerRef.current = setTimeout(() => {
      hideTimerRef.current = null;
      if (!isTooltipHoveredRef.current) {
        setHoveredNode(null);
        setDismissedNodeId(null);
      }
    }, 150);
  }, []);

  useEffect(() => {
    return () => cancelHideTimer();
  }, [cancelHideTimer]);

  const traceNodeIds = useMemo(() => {
    if (!activeTrace?.node_ids) return new Set<string>();
    return new Set(activeTrace.node_ids);
  }, [activeTrace]);

  const traceEdgeKeys = useMemo(() => {
    if (!activeTrace?.hops) return new Set<string>();
    const keys = new Set<string>();
    for (const hop of activeTrace.hops) {
      keys.add(`${hop.from_node.id}->${hop.to_node.id}`);
    }
    return keys;
  }, [activeTrace]);

  // Transform nodes into GPU buffer format
  const gpuNodes = useMemo<GPUNodeData[]>(() => {
    return rawNodes.map((n, idx) => {
      const pos = nodePositions?.get(n.id) || {
        x: (idx % 20) * 160 + ((idx / 20) | 0) * 40,
        y: Math.floor(idx / 20) * 120,
      };
      const kindColor = KIND_COLORS[n.kind.toLowerCase()] || DEFAULT_COLOR;
      const isTrace = traceNodeIds.has(n.id);
      const span = Math.max(1, n.end_line - n.start_line);
      const radius = isTrace ? 12 : Math.max(6, Math.min(18, span * 0.35 + 5));

      return {
        id: n.id,
        x: pos.x,
        y: pos.y,
        radius,
        kind: n.kind,
        color: isTrace ? [0.937, 0.266, 0.266, 1.0] : kindColor,
        isTrace,
        label: n.name || n.id,
      };
    });
  }, [rawNodes, nodePositions, traceNodeIds]);

  // Lookup map for fast edge coordinate resolution
  const nodeCoordMap = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>();
    for (const n of gpuNodes) {
      map.set(n.id, { x: n.x, y: n.y });
    }
    return map;
  }, [gpuNodes]);

  // Transform edges into GPU buffer format
  const gpuEdges = useMemo<GPUEdgeData[]>(() => {
    const edges: GPUEdgeData[] = [];
    for (const e of rawEdges) {
      const src = nodeCoordMap.get(e.from_node_id);
      const tgt = nodeCoordMap.get(e.to_node_id);
      if (!src || !tgt) continue;

      const isTrace = traceEdgeKeys.has(`${e.from_node_id}->${e.to_node_id}`);
      edges.push({
        id: `${e.from_node_id}->${e.to_node_id}`,
        x1: src.x,
        y1: src.y,
        x2: tgt.x,
        y2: tgt.y,
        relationType: e.relation_type,
        color: isTrace ? [0.937, 0.266, 0.266, 1.0] : [0.4, 0.45, 0.55, 0.35],
        isTrace,
      });
    }
    return edges;
  }, [rawEdges, nodeCoordMap, traceEdgeKeys]);

  // Mark underlying React Flow viewport inert while WebGPUCanvas covers the graph
  // so keyboard focus cannot land on obscured DOM nodes or inner node buttons (WCAG 2.4.11).
  useEffect(() => {
    const reactFlowRoot = wrapperRef.current?.closest(".react-flow");
    const viewportEl = reactFlowRoot?.querySelector<HTMLElement>(".react-flow__viewport");
    if (!viewportEl) return;

    viewportEl.setAttribute("inert", "");
    viewportEl.setAttribute("aria-hidden", "true");

    return () => {
      viewportEl.removeAttribute("inert");
      viewportEl.removeAttribute("aria-hidden");
    };
  }, []);

  // Initialize renderer
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const renderer = new WebGPURenderer(canvas);
    rendererRef.current = renderer;

    renderer
      .initialize()
      .then((backend) => {
        onRendererStatusChange?.(backend, renderer.getFps());
        setRenderTrigger((v) => v + 1);
      })
      .catch((err) => {
        console.warn("WebGPU initialization failed, falling back to 2D canvas:", err);
        onRendererStatusChange?.("canvas2d", 0);
        setRenderTrigger((v) => v + 1);
      });

    const handleResize = () => {
      if (!canvas) return;
      const rect = canvas.parentElement?.getBoundingClientRect() || {
        width: window.innerWidth,
        height: window.innerHeight,
      };
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(rect.width * dpr);
      canvas.height = Math.round(rect.height * dpr);
      setRenderTrigger((v) => v + 1);
    };
    handleResize();
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      renderer.dispose();
      rendererRef.current = null;
    };
  }, [onRendererStatusChange]);

  // Animation frame render loop (halts continuous rAF loop when paused or reduced-motion)
  useEffect(() => {
    void renderTrigger;
    let animId: number;

    if (isAnimationPaused) {
      animId = requestAnimationFrame(() => {
        const renderer = rendererRef.current;
        if (renderer) {
          renderer.render(gpuNodes, gpuEdges, viewport, 0, true);
          onRendererStatusChange?.(renderer.getBackend(), 0);
        }
      });
      return () => cancelAnimationFrame(animId);
    }

    const loop = (time: number) => {
      const renderer = rendererRef.current;
      if (renderer) {
        renderer.render(gpuNodes, gpuEdges, viewport, time, false);
        onRendererStatusChange?.(renderer.getBackend(), renderer.getFps());
      }
      animId = requestAnimationFrame(loop);
    };

    animId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(animId);
  }, [gpuNodes, gpuEdges, viewport, onRendererStatusChange, isAnimationPaused, renderTrigger]);

  // Mouse hit testing
  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const renderer = rendererRef.current;
    if (!canvas || !renderer) return;

    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;

    const hit = renderer.hitTest(mouseX, mouseY, viewport, gpuNodes);
    if (hit) {
      cancelHideTimer();
      setHoveredNode((prev) => (prev?.id === hit.id ? prev : hit));
      setDismissedNodeId((prev) => (prev !== null && prev !== hit.id ? null : prev));
    } else if (hoveredNode !== null) {
      scheduleHideHover();
    }
  };

  const handleCanvasMouseLeave = () => {
    if (hoveredNode !== null) {
      scheduleHideHover();
    }
  };

  const handleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const renderer = rendererRef.current;
    if (!canvas || !renderer) return;

    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;

    const hit = renderer.hitTest(mouseX, mouseY, viewport, gpuNodes);
    if (hit) {
      onSelectNode?.(hit.id);
    }
  };

  const activeKeyboardNode =
    focusedIndex >= 0 && focusedIndex < gpuNodes.length ? gpuNodes[focusedIndex] : null;
  const candidateNode = hoveredNode ?? activeKeyboardNode;
  const displayedNode =
    candidateNode && candidateNode.id !== dismissedNodeId ? candidateNode : null;

  useEffect(() => {
    if (!displayedNode) return;
    const handleWindowKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        const wasTooltipHovered = isTooltipHoveredRef.current;
        isTooltipHoveredRef.current = false;
        setDismissedNodeId(displayedNode.id);
        if (wasTooltipHovered) {
          scheduleHideHover();
        }
      }
    };
    window.addEventListener("keydown", handleWindowKeyDown);
    return () => window.removeEventListener("keydown", handleWindowKeyDown);
  }, [displayedNode, scheduleHideHover]);

  useEffect(() => {
    if (!dismissedNodeId) return;
    const handleWindowMouseMove = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        scheduleHideHover();
      }
    };
    window.addEventListener("mousemove", handleWindowMouseMove);
    return () => window.removeEventListener("mousemove", handleWindowMouseMove);
  }, [dismissedNodeId, scheduleHideHover]);

  useEffect(() => {
    if (!activeKeyboardNode) return;
    announce(
      `${activeKeyboardNode.label}, ${activeKeyboardNode.kind}, ${focusedIndex + 1} of ${gpuNodes.length}`,
      { politeness: "polite" }
    );
  }, [activeKeyboardNode, focusedIndex, gpuNodes.length, announce]);

  const handleNavigatorFocus = () => {
    if (gpuNodes.length > 0 && focusedIndex < 0) {
      setFocusedIndex(0);
      setDismissedNodeId(null);
    }
  };

  const handleNavigatorBlur = () => {
    setFocusedIndex(-1);
    setDismissedNodeId(null);
  };

  const handleNavigatorKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (gpuNodes.length === 0) return;
    if (e.key === "Escape") {
      if (displayedNode) {
        e.preventDefault();
        e.stopPropagation();
        isTooltipHoveredRef.current = false;
        setDismissedNodeId(displayedNode.id);
      }
      return;
    }
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      setDismissedNodeId(null);
      setFocusedIndex((prev) => (prev + 1) % gpuNodes.length);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      setDismissedNodeId(null);
      setFocusedIndex((prev) => (prev <= 0 ? gpuNodes.length - 1 : prev - 1));
    } else if (e.key === "Home") {
      e.preventDefault();
      setDismissedNodeId(null);
      setFocusedIndex(0);
    } else if (e.key === "End") {
      e.preventDefault();
      setDismissedNodeId(null);
      setFocusedIndex(gpuNodes.length - 1);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      const target = gpuNodes[focusedIndex >= 0 ? focusedIndex : 0];
      if (target) {
        onSelectNode?.(target.id);
      }
    }
  };

  return (
    <div
      ref={wrapperRef}
      style={{ position: "absolute", inset: 0, pointerEvents: "auto", zIndex: 4 }}
    >
      <canvas
        ref={canvasRef}
        role="img"
        aria-label={`Interactive architecture graph canvas displaying ${gpuNodes.length} symbols and ${gpuEdges.length} connections`}
        data-animation-paused={isAnimationPaused ? "true" : "false"}
        onMouseMove={handleMouseMove}
        onMouseLeave={handleCanvasMouseLeave}
        onClick={handleClick}
        style={{
          width: "100%",
          height: "100%",
          display: "block",
          cursor: hoveredNode ? "pointer" : "default",
        }}
      />
      {hasActiveTrace && (
        <ToggleButton
          pressed={isAnimationPaused}
          className={`vibe-btn vibe-btn-sm glass-panel webgpu-motion-toggle ${isAnimationPaused ? "vibe-btn-active" : ""}`}
          onClick={() => {
            const nextPaused = !isAnimationPaused;
            setUserPausedOverride(nextPaused);
            announce(
              nextPaused ? "Trace pulse animation paused." : "Trace pulse animation resumed.",
              { politeness: "polite" }
            );
          }}
          title={isAnimationPaused ? "Resume trace pulse animation" : "Pause trace pulse animation"}
        >
          {isAnimationPaused ? (
            <Play size={12} aria-hidden="true" />
          ) : (
            <Pause size={12} aria-hidden="true" />
          )}
          <span>{isAnimationPaused ? "Resume Trace Animation" : "Pause Trace Animation"}</span>
        </ToggleButton>
      )}
      {gpuNodes.length > 0 && (
        <button
          type="button"
          className="sr-only-focusable vibe-btn vibe-btn-sm glass-panel"
          aria-label={
            activeKeyboardNode
              ? `Graph symbol ${focusedIndex + 1} of ${gpuNodes.length}: ${activeKeyboardNode.label} (${activeKeyboardNode.kind}). Use arrow keys to browse symbols, press Enter to inspect.`
              : `Keyboard graph symbol navigator (${gpuNodes.length} symbols). Use arrow keys to browse, Enter to inspect.`
          }
          aria-describedby={displayedNode ? tooltipId : undefined}
          onFocus={handleNavigatorFocus}
          onBlur={handleNavigatorBlur}
          onKeyDown={handleNavigatorKeyDown}
          onClick={() => {
            const target = gpuNodes[focusedIndex >= 0 ? focusedIndex : 0];
            if (target) onSelectNode?.(target.id);
          }}
          style={{
            position: "absolute",
            bottom: 24,
            left: "50%",
            transform: "translateX(-50%)",
            zIndex: 20,
            padding: "6px 12px",
            fontSize: 12,
          }}
        >
          {activeKeyboardNode
            ? `${activeKeyboardNode.label} (${activeKeyboardNode.kind}) · ${focusedIndex + 1}/${gpuNodes.length} · Arrow keys to browse, Enter to inspect`
            : `Browse ${gpuNodes.length} graph symbols (Arrow keys, Enter)`}
        </button>
      )}
      {displayedNode && (
        <div
          id={tooltipId}
          role="tooltip"
          onMouseEnter={() => {
            isTooltipHoveredRef.current = true;
            cancelHideTimer();
          }}
          onMouseLeave={() => {
            isTooltipHoveredRef.current = false;
            scheduleHideHover();
          }}
          style={{
            position: "absolute",
            left: displayedNode.x * viewport.zoom + viewport.x + 12,
            top: displayedNode.y * viewport.zoom + viewport.y - 12,
            backgroundColor: "rgba(15, 23, 42, 0.95)",
            border: "1px solid rgba(99, 102, 241, 0.5)",
            borderRadius: 6,
            padding: "4px 8px",
            color: "#ffffff",
            fontSize: 12,
            fontFamily: "Inter, sans-serif",
            pointerEvents: "auto",
            boxShadow: "0 4px 12px rgba(0, 0, 0, 0.5)",
            zIndex: 10,
          }}
        >
          <div style={{ fontWeight: 600 }}>{displayedNode.label}</div>
          <div style={{ color: "#94a3b8", fontSize: 10 }}>Kind: {displayedNode.kind}</div>
        </div>
      )}
    </div>
  );
};
