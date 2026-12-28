import type React from "react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

export const TREE_SIDEBAR_WIDTH = 315;
export const TREE_SIDEBAR_INSET = 332; // 16px left + 315px sidebar + 1px border clearance
export const CODE_INSPECTOR_WIDTH = 430;
export const CODE_INSPECTOR_INSET = 446; // 430px drawer + 16px gap
export const FILTER_PANEL_WIDTH = 220;
export const MOBILE_BREAKPOINT = 768;
export const MIN_CANVAS_WIDTH_FOR_DUAL_RIGHT_RAIL = 160;
export const RIGHT_RAIL_EDGE_PADDING = 48;

export interface MapRoomLayoutInput {
  viewportWidth: number;
  isSidebarOpen: boolean;
  isInspectorOpen: boolean;
  isFilterOpen?: boolean;
}

export interface MapRoomLayoutMetrics {
  /** Left horizontal inset (px) reserved for TreeSidebar on desktop viewports. */
  leftInset: number;
  /** Right horizontal inset (px) reserved for CodeInspectorDrawer when docked beside expanded FilterPanel. */
  rightInset: number;
  /** Whether viewport is wide enough to show FilterPanel beside CodeInspectorDrawer without overlap. */
  canDockRightRail: boolean;
  /** Whether viewport is narrow/mobile (< 768px). */
  isCompactViewport: boolean;
}

/**
 * Pure layout calculation for Map Room docked overlay slots.
 * Guarantees zero overlap between TreeSidebar, React Flow Controls/Legend,
 * FilterPanel, and CodeInspectorDrawer (WCAG 2.2 SC 2.4.11).
 */
export function computeMapRoomLayout({
  viewportWidth,
  isSidebarOpen,
  isInspectorOpen,
  isFilterOpen = true,
}: MapRoomLayoutInput): MapRoomLayoutMetrics {
  const isCompactViewport = viewportWidth < MOBILE_BREAKPOINT;
  const leftInset = isSidebarOpen && !isCompactViewport ? TREE_SIDEBAR_INSET : 0;

  const availableWidth = viewportWidth - leftInset - RIGHT_RAIL_EDGE_PADDING;
  const requiredForDualRightRail =
    CODE_INSPECTOR_WIDTH + FILTER_PANEL_WIDTH + 12 + MIN_CANVAS_WIDTH_FOR_DUAL_RIGHT_RAIL;
  const canDockRightRail = !isCompactViewport && availableWidth >= requiredForDualRightRail;

  const rightInset = isInspectorOpen && isFilterOpen && canDockRightRail ? CODE_INSPECTOR_INSET : 0;

  return {
    leftInset,
    rightInset,
    canDockRightRail,
    isCompactViewport,
  };
}

export interface MapRoomLayoutContextValue extends MapRoomLayoutMetrics {
  isSidebarOpen: boolean;
  isInspectorOpen: boolean;
  isFilterOpen: boolean;
  setIsFilterOpen: (open: boolean) => void;
  cssVariables: React.CSSProperties;
}

const MapRoomLayoutContext = createContext<MapRoomLayoutContextValue | null>(null);

export interface MapRoomLayoutProviderProps {
  isSidebarOpen: boolean;
  isInspectorOpen: boolean;
  onCloseInspector?: () => void;
  defaultFilterOpen?: boolean;
  children: React.ReactNode;
}

export function MapRoomLayoutProvider({
  isSidebarOpen,
  isInspectorOpen,
  onCloseInspector,
  defaultFilterOpen = false,
  children,
}: MapRoomLayoutProviderProps) {
  const [viewportWidth, setViewportWidth] = useState<number>(() =>
    typeof window !== "undefined" ? window.innerWidth : 1280
  );
  const [isFilterOpen, setIsFilterOpenState] = useState<boolean>(defaultFilterOpen);
  const prevInspectorOpenRef = useRef<boolean>(isInspectorOpen);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleResize = () => setViewportWidth(window.innerWidth);
    handleResize();
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  const metrics = useMemo(
    () =>
      computeMapRoomLayout({
        viewportWidth,
        isSidebarOpen,
        isInspectorOpen,
        isFilterOpen,
      }),
    [viewportWidth, isSidebarOpen, isInspectorOpen, isFilterOpen]
  );

  // Right-rail coordination policy on narrow viewports:
  // When CodeInspectorDrawer opens (or viewport shrinks while both are open),
  // collapse FilterPanel so its trigger chip stays reachable without overlap.
  useEffect(() => {
    const inspectorJustOpened = isInspectorOpen && !prevInspectorOpenRef.current;
    prevInspectorOpenRef.current = isInspectorOpen;

    if (isInspectorOpen && !metrics.canDockRightRail && isFilterOpen) {
      if (inspectorJustOpened || !metrics.canDockRightRail) {
        setIsFilterOpenState(false);
      }
    }
  }, [isInspectorOpen, metrics.canDockRightRail, isFilterOpen]);

  const setIsFilterOpen = useCallback(
    (next: boolean) => {
      setIsFilterOpenState(next);
      // On narrow viewports, expanding FilterPanel closes CodeInspectorDrawer so
      // neither right-rail panel obscures focused controls in the other.
      if (next && !metrics.canDockRightRail && isInspectorOpen) {
        onCloseInspector?.();
      }
    },
    [metrics.canDockRightRail, isInspectorOpen, onCloseInspector]
  );

  const cssVariables = useMemo(
    () =>
      ({
        "--map-left-inset": `${metrics.leftInset}px`,
        "--map-right-inset": `${metrics.rightInset}px`,
      }) as React.CSSProperties,
    [metrics.leftInset, metrics.rightInset]
  );

  const value = useMemo<MapRoomLayoutContextValue>(
    () => ({
      ...metrics,
      isSidebarOpen,
      isInspectorOpen,
      isFilterOpen,
      setIsFilterOpen,
      cssVariables,
    }),
    [metrics, isSidebarOpen, isInspectorOpen, isFilterOpen, setIsFilterOpen, cssVariables]
  );

  return <MapRoomLayoutContext.Provider value={value}>{children}</MapRoomLayoutContext.Provider>;
}

export function useOptionalMapRoomLayout(): MapRoomLayoutContextValue | null {
  return useContext(MapRoomLayoutContext);
}

export function useMapRoomLayout(): MapRoomLayoutContextValue {
  const ctx = useContext(MapRoomLayoutContext);
  if (!ctx) {
    throw new Error("useMapRoomLayout must be used within a MapRoomLayoutProvider");
  }
  return ctx;
}
