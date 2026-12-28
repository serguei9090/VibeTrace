import { MiniMap, type MiniMapProps, Panel, useReactFlow } from "@xyflow/react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Maximize2 } from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useRef } from "react";
import { IconButton, useAnnouncer } from "../../../components/ui";

const DEFAULT_PAN_STEP = 120;
const SHIFT_PAN_MULTIPLIER = 3;
const PAN_ANIMATION_MS = 150;
const FIT_VIEW_ANIMATION_MS = 250;
const MINIMAP_CENTER_ANIMATION_MS = 200;
const ANNOUNCEMENT_DEBOUNCE_MS = 300;

export type PanDirection = "up" | "down" | "left" | "right";

export function getMotionDuration(defaultMs: number): number {
  if (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    return 0;
  }
  return defaultMs;
}

function isEditableElement(el: Element | null): boolean {
  if (!el) return false;
  const tagName = el.tagName;
  if (tagName === "INPUT" || tagName === "TEXTAREA" || tagName === "SELECT") {
    return true;
  }
  if (el instanceof HTMLElement && el.isContentEditable) {
    return true;
  }
  const role = el.getAttribute("role");
  return (
    role === "textbox" ||
    role === "searchbox" ||
    role === "combobox" ||
    role === "spinbutton" ||
    role === "slider"
  );
}

export interface CanvasNavigationControlsProps {
  /** Ref to the focusable Map Room canvas region wrapping ReactFlow. */
  canvasContainerRef: React.RefObject<HTMLElement | null>;
}

export function CanvasNavigationControls({ canvasContainerRef }: CanvasNavigationControlsProps) {
  const { getViewport, setViewport, fitView } = useReactFlow();
  const { announce } = useAnnouncer();
  const toolbarRef = useRef<HTMLDivElement | null>(null);

  const panBy = useCallback(
    (direction: PanDirection, largeStep = false) => {
      const viewport = getViewport();
      const step = largeStep ? DEFAULT_PAN_STEP * SHIFT_PAN_MULTIPLIER : DEFAULT_PAN_STEP;
      let nextX = viewport.x;
      let nextY = viewport.y;

      switch (direction) {
        case "up":
          nextY += step;
          break;
        case "down":
          nextY -= step;
          break;
        case "left":
          nextX += step;
          break;
        case "right":
          nextX -= step;
          break;
      }

      setViewport(
        { x: nextX, y: nextY, zoom: viewport.zoom },
        { duration: getMotionDuration(PAN_ANIMATION_MS) }
      );
      announce(`Panned canvas ${direction} to (${Math.round(nextX)}, ${Math.round(nextY)})`, {
        politeness: "polite",
        debounceMs: ANNOUNCEMENT_DEBOUNCE_MS,
      });
    },
    [getViewport, setViewport, announce]
  );

  const handleFitView = useCallback(() => {
    fitView({
      padding: 0.35,
      duration: getMotionDuration(FIT_VIEW_ANIMATION_MS),
      minZoom: 0.15,
      maxZoom: 1,
    });
    announce("Fitted graph to view", {
      politeness: "polite",
      debounceMs: ANNOUNCEMENT_DEBOUNCE_MS,
    });
  }, [fitView, announce]);

  useEffect(() => {
    const container = canvasContainerRef.current;
    if (!container) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }

      const active = document.activeElement;
      if (isEditableElement(active) || isEditableElement(event.target as Element | null)) {
        return;
      }

      const isCanvasFocused =
        active === container ||
        Boolean(active?.classList.contains("react-flow")) ||
        Boolean(active?.classList.contains("react-flow__pane"));
      const isToolbarFocused = Boolean(active && toolbarRef.current?.contains(active));

      if (!isCanvasFocused && !isToolbarFocused) {
        return;
      }

      switch (event.key) {
        case "ArrowUp":
          event.preventDefault();
          panBy("up", event.shiftKey);
          break;
        case "ArrowDown":
          event.preventDefault();
          panBy("down", event.shiftKey);
          break;
        case "ArrowLeft":
          event.preventDefault();
          panBy("left", event.shiftKey);
          break;
        case "ArrowRight":
          event.preventDefault();
          panBy("right", event.shiftKey);
          break;
        case "Home":
          event.preventDefault();
          handleFitView();
          break;
        default:
          break;
      }
    };

    container.addEventListener("keydown", handleKeyDown);
    return () => {
      container.removeEventListener("keydown", handleKeyDown);
    };
  }, [canvasContainerRef, panBy, handleFitView]);

  return (
    <Panel position="bottom-left" className="canvas-nav-panel">
      <div
        ref={toolbarRef}
        role="toolbar"
        aria-label="Canvas panning controls"
        className="canvas-nav-toolbar glass-panel"
      >
        <div className="canvas-nav-slot-up">
          <IconButton
            label="Pan up"
            icon={<ArrowUp size={16} />}
            className="canvas-nav-btn"
            onClick={(e) => panBy("up", e.shiftKey)}
          />
        </div>
        <div className="canvas-nav-slot-left">
          <IconButton
            label="Pan left"
            icon={<ArrowLeft size={16} />}
            className="canvas-nav-btn"
            onClick={(e) => panBy("left", e.shiftKey)}
          />
        </div>
        <div className="canvas-nav-slot-center">
          <IconButton
            label="Fit view"
            icon={<Maximize2 size={15} />}
            className="canvas-nav-btn canvas-nav-btn-fit"
            onClick={handleFitView}
          />
        </div>
        <div className="canvas-nav-slot-right">
          <IconButton
            label="Pan right"
            icon={<ArrowRight size={16} />}
            className="canvas-nav-btn"
            onClick={(e) => panBy("right", e.shiftKey)}
          />
        </div>
        <div className="canvas-nav-slot-down">
          <IconButton
            label="Pan down"
            icon={<ArrowDown size={16} />}
            className="canvas-nav-btn"
            onClick={(e) => panBy("down", e.shiftKey)}
          />
        </div>
      </div>
    </Panel>
  );
}

export type AccessibleMiniMapProps = Omit<MiniMapProps, "onClick" | "onNodeClick">;

export function AccessibleMiniMap(props: AccessibleMiniMapProps) {
  const { getViewport, setCenter, getInternalNode } = useReactFlow();
  const { announce } = useAnnouncer();

  const handleMiniMapClick = useCallback(
    (_event: React.MouseEvent, position: { x: number; y: number }) => {
      const { zoom } = getViewport();
      setCenter(position.x, position.y, {
        zoom,
        duration: getMotionDuration(MINIMAP_CENTER_ANIMATION_MS),
      });
      announce(`Centered canvas at (${Math.round(position.x)}, ${Math.round(position.y)})`, {
        politeness: "polite",
        debounceMs: ANNOUNCEMENT_DEBOUNCE_MS,
      });
    },
    [getViewport, setCenter, announce]
  );

  const handleMiniMapNodeClick = useCallback(
    (
      event: React.MouseEvent,
      node: {
        id: string;
        position: { x: number; y: number };
        data?: Record<string, unknown>;
        measured?: { width?: number; height?: number };
      }
    ) => {
      event.stopPropagation();
      const { zoom } = getViewport();
      const internal = getInternalNode(node.id);
      const absPos = internal?.internals?.positionAbsolute ?? node.position;
      const width = internal?.measured?.width ?? node.measured?.width ?? 0;
      const height = internal?.measured?.height ?? node.measured?.height ?? 0;
      const centerX = absPos.x + width / 2;
      const centerY = absPos.y + height / 2;

      setCenter(centerX, centerY, {
        zoom,
        duration: getMotionDuration(MINIMAP_CENTER_ANIMATION_MS),
      });
      const nodeLabel = String(node.data?.qualified_name || node.data?.label || node.id);
      announce(`Centered canvas on ${nodeLabel}`, {
        politeness: "polite",
        debounceMs: ANNOUNCEMENT_DEBOUNCE_MS,
      });
    },
    [getViewport, getInternalNode, setCenter, announce]
  );

  return <MiniMap {...props} onClick={handleMiniMapClick} onNodeClick={handleMiniMapNodeClick} />;
}
