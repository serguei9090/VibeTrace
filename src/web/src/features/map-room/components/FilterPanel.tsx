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
  X,
} from "lucide-react";
import type React from "react";
import { useCallback, useMemo, useState } from "react";
import { Disclosure, ToggleButton, ToggleGroup } from "../../../components/ui";
import { MAP_ROOM_COPY } from "../../../lib/uiCopy";
import { useOptionalMapRoomLayout } from "../hooks/useMapRoomLayout";
import { ALL_CONNECTION_TYPES, ALL_SYMBOL_KINDS, type LayoutMode } from "../types";

const ALL_SYMBOLS: readonly string[] = ALL_SYMBOL_KINDS;

const SYMBOL_SINGULAR_LABELS: Record<string, string> = {
  function: "Function",
  class: "Class",
  interface: "Interface",
  struct: "Struct",
  trait: "Trait",
  impl: "Impl",
  enum: "Enum",
  variable: "Variable",
  module: "Module",
  endpoint: "Endpoint",
};

const SYMBOL_PLURAL_LABELS: Record<string, string> = {
  function: "Functions",
  class: "Classes",
  interface: "Interfaces",
  struct: "Structs",
  trait: "Traits",
  impl: "Impls",
  enum: "Enums",
  variable: "Variables",
  module: "Modules",
  endpoint: "Endpoints",
};

const SYMBOL_CHIP_TONES: Record<string, "amber" | "indigo" | "purple" | "emerald" | "neutral"> = {
  endpoint: "amber",
  function: "indigo",
  class: "purple",
  interface: "emerald",
};

const CONNECTION_TYPES = [
  { id: "calls", label: "Calls", color: "#38bdf8", stroke: "solid" },
  { id: "routes", label: "Routes (HTTP)", color: "#f59e0b", stroke: "solid" },
  { id: "imports", label: "Imports", color: "#a78bfa", stroke: "dashed" },
  { id: "inherits", label: "Inherits", color: "#34d399", stroke: "solid" },
  { id: "defines", label: "Defines", color: "#94a3b8", stroke: "dotted" },
];

interface ActiveFilterChip {
  id: string;
  label: string;
  ariaLabel: string;
  tone: "amber" | "indigo" | "purple" | "emerald" | "neutral";
  onDismiss: () => void;
}

interface FilterPanelProps {
  activeFilters: Set<string>;
  onToggleFilter: (kind: string) => void;
  onSelectAllSymbols?: () => void;
  onResetSymbols?: () => void;
  activeEdgeTypes: Set<string>;
  onToggleEdgeType: (relType: string) => void;
  onSelectAllConnections?: () => void;
  onResetConnections?: () => void;
  showPrivate: boolean;
  onTogglePrivate: (show: boolean) => void;
  onResetFilters?: () => void;
  layoutMode?: LayoutMode;
  onLayoutModeChange?: (mode: LayoutMode) => void;
  isSidebarOpen?: boolean;
  defaultOpen?: boolean;
}

export const FilterPanel: React.FC<FilterPanelProps> = ({
  activeFilters,
  onToggleFilter,
  onSelectAllSymbols,
  onResetSymbols,
  activeEdgeTypes,
  onToggleEdgeType,
  onSelectAllConnections,
  onResetConnections,
  showPrivate,
  onTogglePrivate,
  onResetFilters,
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

  const handleSelectAllSymbols = useCallback(() => {
    if (onSelectAllSymbols) {
      onSelectAllSymbols();
      return;
    }
    for (const kind of ALL_SYMBOLS) {
      if (!activeFilters.has(kind)) {
        onToggleFilter(kind);
      }
    }
  }, [onSelectAllSymbols, activeFilters, onToggleFilter]);

  const handleResetSymbols = useCallback(() => {
    if (onResetSymbols) {
      onResetSymbols();
      return;
    }
    handleSelectAllSymbols();
  }, [onResetSymbols, handleSelectAllSymbols]);

  const handleSelectAllConnections = useCallback(() => {
    if (onSelectAllConnections) {
      onSelectAllConnections();
      return;
    }
    for (const rel of ALL_CONNECTION_TYPES) {
      if (!activeEdgeTypes.has(rel)) {
        onToggleEdgeType(rel);
      }
    }
  }, [onSelectAllConnections, activeEdgeTypes, onToggleEdgeType]);

  const handleResetConnections = useCallback(() => {
    if (onResetConnections) {
      onResetConnections();
      return;
    }
    handleSelectAllConnections();
  }, [onResetConnections, handleSelectAllConnections]);

  const handleResetAllFilters = () => {
    if (onResetFilters) {
      onResetFilters();
      return;
    }
    handleResetSymbols();
    handleResetConnections();
    if (!showPrivate) {
      onTogglePrivate(true);
    }
  };

  const activeChips = useMemo<ActiveFilterChip[]>(() => {
    const chips: ActiveFilterChip[] = [];

    if (activeFilters.size < ALL_SYMBOLS.length) {
      if (activeFilters.size === 0) {
        chips.push({
          id: "symbols-none",
          label: "No symbols",
          ariaLabel: "Restore all symbol kinds",
          tone: "neutral",
          onDismiss: handleResetSymbols,
        });
      } else if (activeFilters.size <= 3) {
        for (const kind of ALL_SYMBOLS) {
          if (activeFilters.has(kind)) {
            const plural = SYMBOL_PLURAL_LABELS[kind] ?? kind;
            chips.push({
              id: `sym-${kind}`,
              label: plural,
              ariaLabel: `Remove ${plural} filter`,
              tone: SYMBOL_CHIP_TONES[kind] ?? "neutral",
              onDismiss: () => {
                if (activeFilters.size <= 1) {
                  handleResetSymbols();
                } else {
                  onToggleFilter(kind);
                }
              },
            });
          }
        }
      } else {
        for (const kind of ALL_SYMBOLS) {
          if (!activeFilters.has(kind)) {
            const singular = SYMBOL_SINGULAR_LABELS[kind] ?? kind;
            chips.push({
              id: `sym-hide-${kind}`,
              label: `No ${singular}`,
              ariaLabel: `Restore ${singular} symbols`,
              tone: "neutral",
              onDismiss: () => onToggleFilter(kind),
            });
          }
        }
      }
    }

    if (activeEdgeTypes.size < CONNECTION_TYPES.length) {
      if (activeEdgeTypes.size === 0) {
        chips.push({
          id: "edges-none",
          label: "No connections",
          ariaLabel: "Restore all connection types",
          tone: "neutral",
          onDismiss: handleResetConnections,
        });
      } else if (activeEdgeTypes.size <= 2) {
        for (const rel of CONNECTION_TYPES) {
          if (activeEdgeTypes.has(rel.id)) {
            chips.push({
              id: `edge-${rel.id}`,
              label: rel.label,
              ariaLabel: `Remove ${rel.label} connection filter`,
              tone: "neutral",
              onDismiss: () => {
                if (activeEdgeTypes.size <= 1) {
                  handleResetConnections();
                } else {
                  onToggleEdgeType(rel.id);
                }
              },
            });
          }
        }
      } else {
        for (const rel of CONNECTION_TYPES) {
          if (!activeEdgeTypes.has(rel.id)) {
            chips.push({
              id: `edge-hide-${rel.id}`,
              label: `No ${rel.label}`,
              ariaLabel: `Restore ${rel.label} connections`,
              tone: "neutral",
              onDismiss: () => onToggleEdgeType(rel.id),
            });
          }
        }
      }
    }

    if (!showPrivate) {
      chips.push({
        id: "visibility-public-only",
        label: "Public only",
        ariaLabel: "Show private symbols",
        tone: "neutral",
        onDismiss: () => onTogglePrivate(true),
      });
    }

    return chips;
  }, [
    activeFilters,
    activeEdgeTypes,
    showPrivate,
    onToggleFilter,
    onToggleEdgeType,
    onTogglePrivate,
    handleResetSymbols,
    handleResetConnections,
  ]);

  const activeFilterCount = activeChips.length;
  const visibleChips = activeChips.slice(0, 3);
  const hiddenChipsCount = Math.max(0, activeChips.length - visibleChips.length);

  return (
    <>
      <Panel position="top-right" className="filter-panel-container">
        <Disclosure open={isFilterOpen} onOpenChange={setIsFilterOpen} closeOnEscape>
          {({ open: panelOpen, triggerProps: panelTriggerProps, panelProps, containerProps }) => (
            <div {...containerProps} className="filter-panel-wrapper">
              <div className="filter-panel-top-row">
                {activeFilterCount > 0 && (
                  <section
                    className="glass-panel active-filter-summary"
                    aria-label="Active filters"
                  >
                    {visibleChips.map((chip) => (
                      <span
                        key={chip.id}
                        className={`active-filter-chip active-filter-chip-${chip.tone}`}
                      >
                        <span>{chip.label}</span>
                        <button
                          type="button"
                          className="active-filter-chip-dismiss"
                          aria-label={chip.ariaLabel}
                          onClick={chip.onDismiss}
                        >
                          <X size={11} aria-hidden="true" />
                        </button>
                      </span>
                    ))}
                    {hiddenChipsCount > 0 && (
                      <span
                        className="active-filter-more"
                        title={`${hiddenChipsCount} more active filters`}
                      >
                        +{hiddenChipsCount} more
                      </span>
                    )}
                    <button
                      type="button"
                      className="active-filter-reset-btn"
                      onClick={handleResetAllFilters}
                    >
                      Reset filters
                    </button>
                  </section>
                )}

                {!panelOpen && (
                  <button
                    {...panelTriggerProps}
                    className="vibe-btn glass-panel filter-panel-trigger"
                    title="Expand Layout & Filter Controls"
                  >
                    <SlidersHorizontal
                      size={14}
                      aria-hidden="true"
                      style={{ color: "var(--primary)" }}
                    />
                    <span>Layout &amp; Filters</span>
                    {activeFilterCount > 0 && (
                      <span
                        className="filter-count-badge"
                        data-testid="filter-count-badge"
                        title={`${activeFilterCount} active ${activeFilterCount === 1 ? "filter" : "filters"}`}
                      >
                        {activeFilterCount}
                      </span>
                    )}
                    <ChevronLeft size={13} aria-hidden="true" style={{ opacity: 0.6 }} />
                  </button>
                )}
              </div>

              {panelOpen && (
                <div {...panelProps} className="glass-panel filter-panel-body">
                  {/* Header with Collapse Button */}
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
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
                      {activeFilterCount > 0 && (
                        <span className="filter-count-badge">{activeFilterCount}</span>
                      )}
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
                        opacity: 0.85,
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
                          <button {...layoutTrigger} className="filter-section-toggle">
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
                        <div className="filter-section-header">
                          <button {...symbolsTrigger} className="filter-section-toggle">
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
                          <div className="filter-section-actions">
                            <button
                              type="button"
                              className="filter-section-action-btn is-primary"
                              onClick={handleSelectAllSymbols}
                              aria-label="Select all symbol kinds"
                            >
                              Select All
                            </button>
                            <button
                              type="button"
                              className="filter-section-action-btn"
                              onClick={handleResetSymbols}
                              aria-label="Reset symbol kinds"
                            >
                              Reset
                            </button>
                          </div>
                        </div>

                        {isSymbolsOpen && (
                          <fieldset
                            {...symbolsPanel}
                            className="vibe-semantic-fieldset filter-symbols-grid"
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
                        <div className="filter-section-header">
                          <button {...connectionsTrigger} className="filter-section-toggle">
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
                          <div className="filter-section-actions">
                            <button
                              type="button"
                              className="filter-section-action-btn is-primary"
                              onClick={handleSelectAllConnections}
                              aria-label="Select all connection types"
                            >
                              Select All
                            </button>
                            <button
                              type="button"
                              className="filter-section-action-btn"
                              onClick={handleResetConnections}
                              aria-label="Reset connection types"
                            >
                              Reset
                            </button>
                          </div>
                        </div>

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
                      gap: 6,
                    }}
                  >
                    <div
                      style={{
                        fontSize: "11px",
                        fontWeight: 700,
                        opacity: 0.75,
                        textTransform: "uppercase",
                        letterSpacing: "0.04em",
                      }}
                    >
                      Options
                    </div>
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
