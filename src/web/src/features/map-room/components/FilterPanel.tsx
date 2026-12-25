import { Panel } from "@xyflow/react";
import {
  Activity,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Filter,
  GitBranch,
  Layers,
  Map as MapIcon,
  SlidersHorizontal,
} from "lucide-react";
import type React from "react";
import { useEffect, useId, useRef, useState } from "react";
import {
  claimOverlaySlot,
  Disclosure,
  releaseOverlaySlot,
  ToggleButton,
  ToggleGroup,
} from "../../../components/ui";
import type { LayoutMode } from "../types";

const ALL_SYMBOLS = [
  "function",
  "class",
  "interface",
  "struct",
  "trait",
  "impl",
  "enum",
  "variable",
  "module",
  "endpoint",
];

const CONNECTION_TYPES = [
  { id: "calls", label: "Calls", color: "#38bdf8", stroke: "solid" },
  { id: "routes", label: "Routes (HTTP)", color: "#f59e0b", stroke: "solid" },
  { id: "imports", label: "Imports", color: "#a78bfa", stroke: "dashed" },
  { id: "inherits", label: "Inherits", color: "#34d399", stroke: "solid" },
  { id: "defines", label: "Defines", color: "#94a3b8", stroke: "dotted" },
];

interface FilterPanelProps {
  activeFilters: Set<string>;
  onToggleFilter: (kind: string) => void;
  activeEdgeTypes: Set<string>;
  onToggleEdgeType: (relType: string) => void;
  showPrivate: boolean;
  onTogglePrivate: (show: boolean) => void;
  impactMode: boolean;
  onToggleImpact: (impact: boolean) => void;
  layoutMode?: LayoutMode;
  onLayoutModeChange?: (mode: LayoutMode) => void;
  isSidebarOpen?: boolean;
  /** Controlled expanded state for right-rail overlay slot coordination. */
  isOpen?: boolean;
  /** Callback when the filter panel expands or collapses. */
  onOpenChange?: (open: boolean) => void;
  /** Optional exclusive overlay slot name (default "right-rail"). */
  slot?: string;
}

export const FilterPanel: React.FC<FilterPanelProps> = ({
  activeFilters,
  onToggleFilter,
  activeEdgeTypes,
  onToggleEdgeType,
  showPrivate,
  onTogglePrivate,
  impactMode,
  onToggleImpact,
  layoutMode = "map",
  onLayoutModeChange,
  isSidebarOpen = false,
  isOpen: controlledOpen,
  onOpenChange,
  slot = "right-rail",
}) => {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const isControlled = controlledOpen !== undefined;
  const isExpanded = isControlled ? controlledOpen : uncontrolledOpen;
  const slotId = useId();
  const prevExpandedRef = useRef(isExpanded);
  const hideButtonRef = useRef<HTMLButtonElement | null>(null);

  const handleOpenChange = (nextOpen: boolean) => {
    if (!isControlled) {
      setUncontrolledOpen(nextOpen);
    }
    onOpenChange?.(nextOpen);
  };

  const handleCloseRef = useRef(() => handleOpenChange(false));
  handleCloseRef.current = () => handleOpenChange(false);

  useEffect(() => {
    if (!isExpanded || !slot) {
      return;
    }
    claimOverlaySlot(slot, slotId, () => handleCloseRef.current());
    return () => {
      releaseOverlaySlot(slot, slotId);
    };
  }, [isExpanded, slot, slotId]);

  useEffect(() => {
    const wasExpanded = prevExpandedRef.current;
    prevExpandedRef.current = isExpanded;
    if (!wasExpanded && isExpanded) {
      hideButtonRef.current?.focus({ preventScroll: true });
    }
  }, [isExpanded]);

  const [openSections, setOpenSections] = useState({
    layout: true,
    symbols: true,
    connections: true,
    options: true,
  });

  const toggleSection = (section: keyof typeof openSections) => {
    setOpenSections((prev) => ({ ...prev, [section]: !prev[section] }));
  };

  return (
    <>
      <Panel
        position="top-right"
        style={{
          marginTop: "88px",
          marginRight: "16px",
          zIndex: "var(--z-sidebar)",
        }}
      >
        <Disclosure open={isExpanded} onOpenChange={handleOpenChange} closeOnEscape>
          {({ open: panelOpen, triggerProps: panelTriggerProps, panelProps, containerProps }) => (
            <div {...containerProps}>
              {!panelOpen ? (
                <button
                  {...panelTriggerProps}
                  className="vibe-btn glass-panel"
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 7,
                    padding: "8px 14px",
                    cursor: "pointer",
                    boxShadow: "0 4px 20px rgba(0, 0, 0, 0.5)",
                    border: "1px solid rgba(99, 102, 241, 0.35)",
                    background: "rgba(18, 20, 32, 0.94)",
                    color: "var(--text-main)",
                    borderRadius: "8px",
                    fontSize: "12px",
                    fontWeight: 600,
                  }}
                  title="Expand Layout & Filter Controls"
                >
                  <SlidersHorizontal
                    size={14}
                    aria-hidden="true"
                    style={{ color: "var(--primary)" }}
                  />
                  <span>Layout & Filters</span>
                  <ChevronLeft size={13} aria-hidden="true" style={{ opacity: 0.6 }} />
                </button>
              ) : (
                <div
                  {...panelProps}
                  className="glass-panel map-scroll-container"
                  style={{
                    padding: "12px",
                    display: "flex",
                    flexDirection: "column",
                    gap: 10,
                    minWidth: "200px",
                    maxWidth: "min(220px, calc(100vw - 32px))",
                    maxHeight: "calc(100vh - 130px)",
                    overflowY: "auto",
                    boxShadow: "0 8px 32px rgba(0, 0, 0, 0.5)",
                  }}
                >
                  {/* Header with Collapse Button */}
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      paddingBottom: 6,
                      borderBottom: "1px solid var(--border-color)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        fontSize: "12px",
                        fontWeight: 700,
                        color: "var(--text-main)",
                      }}
                    >
                      <SlidersHorizontal
                        size={13}
                        aria-hidden="true"
                        style={{ color: "var(--primary)" }}
                      />
                      <span>Controls</span>
                    </div>
                    <button
                      {...panelTriggerProps}
                      ref={(node) => {
                        panelTriggerProps.ref.current = node;
                        hideButtonRef.current = node;
                      }}
                      className="vibe-btn vibe-btn-sm"
                      style={{
                        padding: "2px 6px",
                        fontSize: "11px",
                        display: "flex",
                        alignItems: "center",
                        gap: 3,
                        opacity: 0.8,
                      }}
                      title="Collapse Panel"
                    >
                      <span>Hide</span>
                      <ChevronRight size={12} aria-hidden="true" />
                    </button>
                  </div>

                  {/* Section 1: Layout Mode */}
                  {onLayoutModeChange && (
                    <Disclosure
                      open={openSections.layout}
                      onOpenChange={() => toggleSection("layout")}
                      closeOnEscape={false}
                    >
                      {({
                        open: isLayoutOpen,
                        triggerProps: layoutTrigger,
                        panelProps: layoutPanel,
                      }) => (
                        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                          <button
                            {...layoutTrigger}
                            style={{
                              background: "none",
                              border: "none",
                              padding: 0,
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              cursor: "pointer",
                              color: "inherit",
                              fontSize: "11px",
                              fontWeight: 700,
                              opacity: 0.75,
                              textTransform: "uppercase",
                              letterSpacing: "0.04em",
                            }}
                          >
                            <span style={{ display: "flex", alignItems: "center", gap: 5 }}>
                              <Layers size={11} aria-hidden="true" /> Layout Mode
                            </span>
                            {isLayoutOpen ? (
                              <ChevronDown size={12} aria-hidden="true" />
                            ) : (
                              <ChevronRight size={12} aria-hidden="true" />
                            )}
                          </button>

                          {isLayoutOpen && (
                            <ToggleGroup
                              {...layoutPanel}
                              label="Layout Mode"
                              className=""
                              style={{ display: "flex", flexDirection: "column", gap: 5 }}
                            >
                              {(
                                [
                                  {
                                    id: "map",
                                    label: "Architecture Map",
                                    icon: <MapIcon size={13} aria-hidden="true" />,
                                  },
                                  {
                                    id: "trace",
                                    label: "Tracepath LR",
                                    icon: <GitBranch size={13} aria-hidden="true" />,
                                  },
                                  {
                                    id: "impact",
                                    label: "Blast Radius",
                                    icon: <Activity size={13} aria-hidden="true" />,
                                  },
                                ] as const
                              ).map((item) => (
                                <ToggleButton
                                  key={item.id}
                                  pressed={layoutMode === item.id}
                                  onClick={() => onLayoutModeChange(item.id)}
                                  className={`vibe-btn vibe-btn-sm ${layoutMode === item.id ? "vibe-btn-active" : ""}`}
                                  style={{
                                    justifyContent: "flex-start",
                                    width: "100%",
                                  }}
                                >
                                  {item.icon}
                                  <span>{item.label}</span>
                                </ToggleButton>
                              ))}
                            </ToggleGroup>
                          )}
                        </div>
                      )}
                    </Disclosure>
                  )}

                  {/* Section 2: Symbol Filters */}
                  <Disclosure
                    open={openSections.symbols}
                    onOpenChange={() => toggleSection("symbols")}
                    closeOnEscape={false}
                  >
                    {({
                      open: isSymbolsOpen,
                      triggerProps: symbolsTrigger,
                      panelProps: symbolsPanel,
                    }) => (
                      <div
                        style={{
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                          borderTop: "1px solid var(--border-color)",
                          paddingTop: 8,
                        }}
                      >
                        <button
                          {...symbolsTrigger}
                          style={{
                            background: "none",
                            border: "none",
                            padding: 0,
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            cursor: "pointer",
                            color: "inherit",
                            fontSize: "11px",
                            fontWeight: 700,
                            opacity: 0.75,
                            textTransform: "uppercase",
                            letterSpacing: "0.04em",
                          }}
                        >
                          <span style={{ display: "flex", alignItems: "center", gap: 5 }}>
                            <Filter size={11} aria-hidden="true" /> Symbols ({activeFilters.size}/
                            {ALL_SYMBOLS.length})
                          </span>
                          {isSymbolsOpen ? (
                            <ChevronDown size={12} aria-hidden="true" />
                          ) : (
                            <ChevronRight size={12} aria-hidden="true" />
                          )}
                        </button>

                        {isSymbolsOpen && (
                          <div
                            {...symbolsPanel}
                            style={{ display: "flex", flexDirection: "column", gap: 5 }}
                          >
                            {ALL_SYMBOLS.map((kind) => (
                              <label
                                key={kind}
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 6,
                                  fontSize: "12px",
                                  cursor: "pointer",
                                }}
                              >
                                <input
                                  type="checkbox"
                                  checked={activeFilters.has(kind)}
                                  onChange={() => onToggleFilter(kind)}
                                />
                                <span style={{ textTransform: "capitalize" }}>{kind}</span>
                              </label>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </Disclosure>

                  {/* Section 3: Connection Types */}
                  <Disclosure
                    open={openSections.connections}
                    onOpenChange={() => toggleSection("connections")}
                    closeOnEscape={false}
                  >
                    {({
                      open: isConnectionsOpen,
                      triggerProps: connectionsTrigger,
                      panelProps: connectionsPanel,
                    }) => (
                      <div
                        style={{
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                          borderTop: "1px solid var(--border-color)",
                          paddingTop: 8,
                        }}
                      >
                        <button
                          {...connectionsTrigger}
                          style={{
                            background: "none",
                            border: "none",
                            padding: 0,
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            cursor: "pointer",
                            color: "inherit",
                            fontSize: "11px",
                            fontWeight: 700,
                            opacity: 0.75,
                            textTransform: "uppercase",
                            letterSpacing: "0.04em",
                          }}
                        >
                          <span style={{ display: "flex", alignItems: "center", gap: 5 }}>
                            <GitBranch size={11} aria-hidden="true" /> Connections (
                            {activeEdgeTypes.size}/{CONNECTION_TYPES.length})
                          </span>
                          {isConnectionsOpen ? (
                            <ChevronDown size={12} aria-hidden="true" />
                          ) : (
                            <ChevronRight size={12} aria-hidden="true" />
                          )}
                        </button>

                        {isConnectionsOpen && (
                          <div
                            {...connectionsPanel}
                            style={{ display: "flex", flexDirection: "column", gap: 5 }}
                          >
                            {CONNECTION_TYPES.map((rel) => (
                              <label
                                key={rel.id}
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 6,
                                  fontSize: "12px",
                                  cursor: "pointer",
                                }}
                              >
                                <input
                                  type="checkbox"
                                  checked={activeEdgeTypes.has(rel.id)}
                                  onChange={() => onToggleEdgeType(rel.id)}
                                />
                                <span
                                  style={{
                                    display: "inline-block",
                                    width: 14,
                                    height: 2,
                                    backgroundColor: rel.color,
                                    borderRadius: 1,
                                  }}
                                />
                                <span>{rel.label}</span>
                              </label>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </Disclosure>

                  {/* Section 4: Options */}
                  <div
                    style={{
                      borderTop: "1px solid var(--border-color)",
                      paddingTop: 8,
                      display: "flex",
                      flexDirection: "column",
                      gap: 7,
                    }}
                  >
                    <label
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        fontSize: "12px",
                        cursor: "pointer",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={showPrivate}
                        onChange={() => onTogglePrivate(!showPrivate)}
                      />
                      <span>Show Private</span>
                    </label>
                    <label
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        fontSize: "12px",
                        cursor: "pointer",
                        color: impactMode ? "#f87171" : "inherit",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={impactMode}
                        onChange={() => onToggleImpact(!impactMode)}
                      />
                      <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                        <Activity size={12} aria-hidden="true" /> Deep Impact Mode
                      </span>
                    </label>
                  </div>
                </div>
              )}
            </div>
          )}
        </Disclosure>
      </Panel>

      {/* Bottom Left Legend */}
      <Panel
        position="bottom-left"
        className="glass-panel"
        style={{
          padding: "8px 12px",
          marginBottom: 20,
          marginLeft: isSidebarOpen ? 370 : 68,
          transition: "margin-left 0.25s ease",
          zIndex: "var(--z-sidebar)",
        }}
      >
        <div
          style={{
            fontSize: "11px",
            color: "var(--text-dim)",
            display: "flex",
            alignItems: "center",
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          <span style={{ fontWeight: 600, color: "var(--text-main)" }}>Nodes:</span>
          <span
            style={{
              display: "inline-block",
              width: 8,
              height: 8,
              background: "#6366f1",
              borderRadius: 2,
            }}
          />{" "}
          Function
          <span
            style={{
              display: "inline-block",
              width: 8,
              height: 8,
              background: "#a855f7",
              borderRadius: 2,
            }}
          />{" "}
          Class
          <span
            style={{
              display: "inline-block",
              width: 8,
              height: 8,
              background: "#10b981",
              borderRadius: 2,
            }}
          />{" "}
          Interface
          <span
            style={{
              display: "inline-block",
              width: 8,
              height: 8,
              background: "#f59e0b",
              borderRadius: 2,
            }}
          />{" "}
          Endpoint
          <span style={{ opacity: 0.4 }}>|</span>
          <span style={{ fontWeight: 600, color: "var(--text-main)" }}>Lines:</span>
          <span
            style={{
              display: "inline-block",
              width: 12,
              height: 2,
              background: "#38bdf8",
            }}
          />{" "}
          Calls
          <span
            style={{
              display: "inline-block",
              width: 12,
              height: 2,
              background: "#a78bfa",
            }}
          />{" "}
          Imports
        </div>
      </Panel>
    </>
  );
};
