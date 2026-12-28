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
import { useState } from "react";
import { Disclosure, ToggleButton, ToggleGroup } from "../../../components/ui";
import { MAP_ROOM_COPY } from "../../../lib/uiCopy";
import { useOptionalMapRoomLayout } from "../hooks/useMapRoomLayout";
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
  defaultOpen?: boolean;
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
  defaultOpen = false,
}) => {
  const layout = useOptionalMapRoomLayout();
  const [localOpen, setLocalOpen] = useState(defaultOpen);
  const isFilterOpen = layout ? layout.isFilterOpen : localOpen;
  const setIsFilterOpen = layout ? layout.setIsFilterOpen : setLocalOpen;
  const effectiveSidebarOpen = layout ? layout.isSidebarOpen : isSidebarOpen;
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
      <Panel position="top-right" className="filter-panel-container">
        <Disclosure open={isFilterOpen} onOpenChange={setIsFilterOpen} closeOnEscape>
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
                <div {...panelProps} className="glass-panel filter-panel-body">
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
                              minWidth: "var(--target-min-size)",
                              minHeight: "var(--target-min-size)",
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
                                    label: MAP_ROOM_COPY.layoutModes.map,
                                    icon: <MapIcon size={13} aria-hidden="true" />,
                                  },
                                  {
                                    id: "trace",
                                    label: MAP_ROOM_COPY.layoutModes.trace,
                                    icon: <GitBranch size={13} aria-hidden="true" />,
                                  },
                                  {
                                    id: "impact",
                                    label: MAP_ROOM_COPY.layoutModes.impact,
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
                            minWidth: "var(--target-min-size)",
                            minHeight: "var(--target-min-size)",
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
                          <fieldset
                            {...symbolsPanel}
                            className="vibe-semantic-fieldset"
                            style={{ display: "flex", flexDirection: "column", gap: 5 }}
                          >
                            <legend className="sr-only">Symbols</legend>
                            {ALL_SYMBOLS.map((kind) => (
                              <label
                                key={kind}
                                style={{
                                  minHeight: "var(--target-min-size)",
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
                          </fieldset>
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
                            minWidth: "var(--target-min-size)",
                            minHeight: "var(--target-min-size)",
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
                          <fieldset
                            {...connectionsPanel}
                            className="vibe-semantic-fieldset"
                            style={{ display: "flex", flexDirection: "column", gap: 5 }}
                          >
                            <legend className="sr-only">Connections</legend>
                            {CONNECTION_TYPES.map((rel) => (
                              <label
                                key={rel.id}
                                style={{
                                  minHeight: "var(--target-min-size)",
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
                                <svg
                                  width="20"
                                  height="8"
                                  viewBox="0 0 20 8"
                                  aria-hidden="true"
                                  focusable="false"
                                  style={{ flexShrink: 0 }}
                                >
                                  <line
                                    x1="1"
                                    y1="4"
                                    x2="19"
                                    y2="4"
                                    stroke={rel.color}
                                    strokeWidth="2"
                                    strokeLinecap="round"
                                    strokeDasharray={
                                      rel.stroke === "dashed"
                                        ? "4 2"
                                        : rel.stroke === "dotted"
                                          ? "1.5 2"
                                          : undefined
                                    }
                                  />
                                </svg>
                                <span>{rel.label}</span>
                              </label>
                            ))}
                          </fieldset>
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
                        minHeight: "var(--target-min-size)",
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
                        minHeight: "var(--target-min-size)",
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

      {/* Bottom Left Legend Toggle Chip & Popover */}
      <Panel
        position="bottom-left"
        className={`map-legend-panel ${effectiveSidebarOpen ? "sidebar-open" : ""}`}
      >
        <Disclosure defaultOpen={false} closeOnEscape>
          {({ open: legendOpen, triggerProps: legendTriggerProps, panelProps, containerProps }) => (
            <div {...containerProps} className="map-legend-container">
              {legendOpen && (
                <div {...panelProps} className="glass-panel map-legend-popover">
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
                </div>
              )}

              <button
                {...legendTriggerProps}
                className={`vibe-btn glass-panel map-legend-trigger ${legendOpen ? "vibe-btn-active" : ""}`}
                title={legendOpen ? "Hide Node & Edge Legend" : "Show Node & Edge Legend"}
              >
                <span className="map-legend-dots" aria-hidden="true">
                  <span style={{ background: "#818cf8" }} />
                  <span style={{ background: "#34d399" }} />
                </span>
                <span>Legend</span>
              </button>
            </div>
          )}
        </Disclosure>
      </Panel>
    </>
  );
};
