import { Panel } from "@xyflow/react";
import axios from "axios";
import { ArrowRight, Bookmark, ChevronUp, GitBranch, GitFork, Trash2, X } from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Disclosure,
  IconButton,
  LabeledField,
  ScrollRegion,
  StatusRegion,
  ToggleButton,
  ToggleGroup,
  useActionFeedback,
} from "../../../components/ui";
import type {
  RawGraphNode,
  ReachableSymbolsResponse,
  SavedTrace,
  TracePathResponse,
} from "../types";

interface TracePathBarProps {
  apiUrl: string;
  nodes: RawGraphNode[];
  activeTrace: TracePathResponse | null;
  onTraceResult: (res: TracePathResponse | null) => void;
  isSidebarOpen?: boolean;
}

export const TracePathBar: React.FC<TracePathBarProps> = ({
  apiUrl,
  nodes,
  activeTrace,
  onTraceResult,
  isSidebarOpen = false,
}) => {
  const [fromSymbol, setFromSymbol] = useState("");
  const [toSymbol, setToSymbol] = useState("");
  const [busy, setBusy] = useState(false);
  const [traceError, setTraceError] = useState<string | null>(null);

  const [onlyReachable, setOnlyReachable] = useState(true);
  const [detectSplits, setDetectSplits] = useState(true);
  const [reachableSymbols, setReachableSymbols] = useState<string[]>([]);
  const [isFetchingReachable, setIsFetchingReachable] = useState(false);
  const [selectedRouteIdx, setSelectedRouteIdx] = useState<number>(0);

  const [savedTraces, setSavedTraces] = useState<SavedTrace[]>([]);
  const [selectedSavedId, setSelectedSavedId] = useState<string>("");
  const [showSavePrompt, setShowSavePrompt] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [remoteSymbolOptions, setRemoteSymbolOptions] = useState<string[]>([]);
  const [isExpanded, setIsExpanded] = useState(Boolean(activeTrace));
  const { announce, runAction } = useActionFeedback();

  useEffect(() => {
    if (activeTrace) {
      setIsExpanded(true);
    }
  }, [activeTrace]);

  useEffect(() => {
    const query = fromSymbol.trim() || toSymbol.trim();
    if (query.length < 2) {
      setRemoteSymbolOptions([]);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const res = await axios.get<RawGraphNode[]>(`${apiUrl}/api/search`, {
          params: { q: query, limit: 25 },
        });
        if (!cancelled && Array.isArray(res.data)) {
          setRemoteSymbolOptions(
            res.data.map((n) => n.qualified_name || n.name).filter((s): s is string => Boolean(s))
          );
        }
      } catch {
        // fallback to local slice options
      }
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [fromSymbol, toSymbol, apiUrl]);

  const symbolOptions = useMemo(
    () =>
      Array.from(
        new Set([
          ...remoteSymbolOptions,
          ...nodes.map((n) => n.qualified_name || n.name).filter(Boolean),
        ])
      ).slice(0, 300),
    [nodes, remoteSymbolOptions]
  );

  // Debounced fetch of reachable downstream symbols when fromSymbol changes
  useEffect(() => {
    if (!onlyReachable || !fromSymbol.trim()) {
      setReachableSymbols([]);
      return;
    }

    let cancelled = false;
    const trimmedFrom = fromSymbol.trim();

    const timer = setTimeout(async () => {
      setIsFetchingReachable(true);
      try {
        const res = await axios.get<ReachableSymbolsResponse>(`${apiUrl}/api/reachable`, {
          params: { from_symbol: trimmedFrom, max_depth: 8 },
        });
        if (!cancelled) {
          const symbols = res.data.reachable_symbols || [];
          setReachableSymbols(symbols);
          announce(
            `${symbols.length} reachable ${symbols.length === 1 ? "symbol" : "symbols"} from ${trimmedFrom}`,
            { politeness: "polite", debounceMs: 350 }
          );
        }
      } catch {
        if (!cancelled) {
          setReachableSymbols([]);
        }
      } finally {
        if (!cancelled) {
          setIsFetchingReachable(false);
        }
      }
    }, 250);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [fromSymbol, onlyReachable, apiUrl, announce]);

  const toOptions = useMemo(() => {
    if (onlyReachable && reachableSymbols.length > 0) {
      return reachableSymbols;
    }
    return symbolOptions;
  }, [onlyReachable, reachableSymbols, symbolOptions]);

  const fetchSavedTraces = useCallback(async () => {
    try {
      const res = await axios.get<SavedTrace[]>(`${apiUrl}/api/saved-traces`);
      setSavedTraces(res.data);
    } catch {
      // silently ignore if api is offline
    }
  }, [apiUrl]);

  useEffect(() => {
    fetchSavedTraces();
  }, [fetchSavedTraces]);

  const executeTrace = async (from: string, to: string) => {
    if (!from.trim() || !to.trim()) return;
    setBusy(true);
    setTraceError(null);
    setSelectedRouteIdx(0);
    try {
      const res = await axios.get<TracePathResponse>(`${apiUrl}/api/trace`, {
        params: {
          from_symbol: from.trim(),
          to_symbol: to.trim(),
          max_depth: 6,
          detect_splits: detectSplits,
        },
      });
      onTraceResult(res.data);
      if (!res.data.found) {
        setTraceError(`No execution path found between '${from}' and '${to}'.`);
      }
    } catch (err: unknown) {
      if (axios.isAxiosError(err)) {
        setTraceError(err.response?.data?.detail || err.message || "Trace request failed");
      } else {
        setTraceError(err instanceof Error ? err.message : "Trace request failed");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleTrace = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeTrace(fromSymbol, toSymbol);
  };

  const selectRoute = (idx: number) => {
    if (!activeTrace?.paths?.[idx]) return;
    setSelectedRouteIdx(idx);
    const chosenPath = activeTrace.paths[idx];
    const nodeIds = [chosenPath[0].from_node.id, ...chosenPath.map((h) => h.to_node.id)];
    onTraceResult({
      ...activeTrace,
      activeRouteIndex: idx,
      hops: chosenPath,
      node_ids: nodeIds,
    });
  };

  const handleSelectSaved = async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value;
    setSelectedSavedId(val);
    if (!val) return;
    const found = savedTraces.find((t) => String(t.id) === val);
    if (found) {
      setFromSymbol(found.from_symbol);
      setToSymbol(found.to_symbol);
      await executeTrace(found.from_symbol, found.to_symbol);
    }
  };

  const handleSaveTrace = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = saveName.trim();
    if (!trimmedName || !fromSymbol.trim() || !toSymbol.trim()) return;
    setTraceError(null);
    await runAction(
      async () => {
        await axios.post(`${apiUrl}/api/saved-traces`, {
          name: trimmedName,
          from_symbol: fromSymbol.trim(),
          to_symbol: toSymbol.trim(),
          max_depth: 6,
        });
        setShowSavePrompt(false);
        setSaveName("");
        await fetchSavedTraces();
      },
      {
        success: `Saved trace bookmark ${trimmedName}.`,
        announceError: false,
        errorFallback: "Failed to save trace",
        onError: (_err, msg) => setTraceError(msg),
      }
    );
  };

  const handleDeleteSaved = async () => {
    if (!selectedSavedId) return;
    const deletedName = savedTraces.find((t) => String(t.id) === selectedSavedId)?.name;
    setTraceError(null);
    await runAction(
      async () => {
        await axios.delete(`${apiUrl}/api/saved-traces/${selectedSavedId}`);
        setSelectedSavedId("");
        await fetchSavedTraces();
      },
      {
        success: deletedName ? `Deleted trace bookmark ${deletedName}.` : "Deleted trace bookmark.",
        announceError: false,
        errorFallback: "Failed to delete trace bookmark.",
        onError: (_err, msg) => setTraceError(msg),
      }
    );
  };

  const handleClear = () => {
    setFromSymbol("");
    setToSymbol("");
    setSelectedSavedId("");
    setTraceError(null);
    onTraceResult(null);
  };

  return (
    <Panel
      position="top-left"
      className={`trace-path-panel ${isSidebarOpen ? "sidebar-open" : ""}`}
    >
      <Disclosure open={isExpanded} onOpenChange={setIsExpanded} closeOnEscape>
        {({ open, triggerProps, panelProps, containerProps }) => (
          <div {...containerProps}>
            {!open ? (
              <button
                {...triggerProps}
                className="vibe-btn glass-panel trace-path-trigger"
                title="Expand Tracepath Query Panel"
              >
                <GitBranch size={14} color="#34d399" aria-hidden="true" />
                <span>Tracepath</span>
              </button>
            ) : (
              <div {...panelProps} className="glass-panel trace-path-body">
                <form
                  onSubmit={handleTrace}
                  style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      fontSize: "12px",
                      fontWeight: 600,
                      color: "#34d399",
                    }}
                  >
                    <GitBranch size={14} aria-hidden="true" />
                    <span>Tracepath</span>
                  </div>

                  {savedTraces.length > 0 && (
                    <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                      <LabeledField label="Saved Architectural Traces" visuallyHidden>
                        {(fieldId) => (
                          <select
                            id={fieldId}
                            value={selectedSavedId}
                            onChange={handleSelectSaved}
                            className="vibe-input"
                            style={{
                              fontSize: "0.6875rem",
                              padding: "0.1875rem 0.5rem",
                              minHeight: "var(--control-height-sm)",
                              background: "rgba(16, 185, 129, 0.1)",
                              borderColor: "var(--border-control-accent, #10b981)",
                              color: "#6ee7b7",
                              cursor: "pointer",
                              maxWidth: "min(160px, 100%)",
                            }}
                            title="Saved Architectural Traces"
                          >
                            <option value="">★ Bookmarks ({savedTraces.length})</option>
                            {savedTraces.map((t) => (
                              <option key={t.id} value={String(t.id)}>
                                {t.name}
                              </option>
                            ))}
                          </select>
                        )}
                      </LabeledField>
                      {selectedSavedId && (
                        <IconButton
                          label="Delete saved bookmark"
                          onClick={handleDeleteSaved}
                          className="vibe-btn vibe-btn-icon-sm"
                          style={{ color: "#f87171" }}
                          icon={<Trash2 size={12} />}
                        />
                      )}
                    </div>
                  )}

                  <LabeledField label="From symbol" visuallyHidden>
                    {(fieldId) => (
                      <input
                        id={fieldId}
                        list="vibetrace-from-symbols"
                        className="vibe-input"
                        style={{
                          width: "min(155px, 100%)",
                          flex: "1 1 110px",
                          minWidth: 0,
                          padding: "0.1875rem 0.5rem",
                          minHeight: "var(--control-height-sm)",
                          fontSize: "0.75rem",
                        }}
                        placeholder="From symbol..."
                        value={fromSymbol}
                        onChange={(e) => setFromSymbol(e.target.value)}
                      />
                    )}
                  </LabeledField>
                  <ArrowRight
                    size={13}
                    style={{ opacity: 0.6, flexShrink: 0 }}
                    aria-hidden="true"
                  />
                  <LabeledField label="To symbol" visuallyHidden>
                    {(fieldId) => (
                      <input
                        id={fieldId}
                        list="vibetrace-to-symbols"
                        className="vibe-input"
                        style={{
                          width: "min(155px, 100%)",
                          flex: "1 1 110px",
                          minWidth: 0,
                          padding: "0.1875rem 0.5rem",
                          minHeight: "var(--control-height-sm)",
                          fontSize: "0.75rem",
                        }}
                        placeholder="To symbol..."
                        value={toSymbol}
                        onChange={(e) => setToSymbol(e.target.value)}
                      />
                    )}
                  </LabeledField>

                  <datalist id="vibetrace-from-symbols">
                    {symbolOptions.map((sym) => (
                      <option key={sym} value={sym} />
                    ))}
                  </datalist>

                  <datalist id="vibetrace-to-symbols">
                    {toOptions.map((sym) => (
                      <option key={sym} value={sym} />
                    ))}
                  </datalist>

                  <button
                    type="submit"
                    className="vibe-btn vibe-btn-sm vibe-btn-success"
                    disabled={busy || !fromSymbol.trim() || !toSymbol.trim()}
                  >
                    {busy ? "Tracing..." : "Trace"}
                  </button>

                  {activeTrace?.found && !showSavePrompt && (
                    <button
                      type="button"
                      onClick={() => setShowSavePrompt(true)}
                      className="vibe-btn vibe-btn-sm"
                      style={{
                        background: "rgba(245, 158, 11, 0.15)",
                        borderColor: "rgba(245, 158, 11, 0.4)",
                        color: "#fbbf24",
                      }}
                      title="Bookmark this tracepath"
                    >
                      <Bookmark size={12} />
                      <span>Save</span>
                    </button>
                  )}

                  {(activeTrace || traceError) && (
                    <IconButton
                      label="Clear tracepath"
                      onClick={handleClear}
                      className="vibe-btn vibe-btn-icon-sm"
                      icon={<X size={13} />}
                    />
                  )}

                  <button
                    {...triggerProps}
                    className="vibe-btn vibe-btn-sm"
                    style={{
                      marginLeft: "auto",
                      padding: "2px 6px",
                      fontSize: "11px",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 3,
                    }}
                    title="Collapse Tracepath Panel"
                  >
                    <span>Hide</span>
                    <ChevronUp size={12} aria-hidden="true" />
                  </button>
                </form>

                {/* Intelligence Controls Row: Toggles for Reachable Only & Split Detection */}
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: "8px 14px",
                    fontSize: "0.6875rem",
                    color: "var(--text-dim)",
                    paddingTop: "2px",
                    borderTop: "1px solid rgba(255, 255, 255, 0.06)",
                  }}
                >
                  <label
                    style={{
                      minHeight: "var(--target-min-size)",
                      display: "flex",
                      alignItems: "center",
                      gap: 5,
                      cursor: "pointer",
                      userSelect: "none",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={onlyReachable}
                      onChange={(e) => setOnlyReachable(e.target.checked)}
                    />
                    <span style={{ color: onlyReachable ? "#6ee7b7" : "inherit" }}>
                      Reachable Only
                    </span>
                    {onlyReachable && fromSymbol.trim() && (
                      <span
                        style={{
                          color: "#10b981",
                          fontSize: "10px",
                          fontWeight: 600,
                          background: "rgba(16, 185, 129, 0.15)",
                          padding: "1px 6px",
                          borderRadius: "4px",
                        }}
                      >
                        {isFetchingReachable
                          ? "searching..."
                          : `${reachableSymbols.length} reachable`}
                      </span>
                    )}
                  </label>

                  <label
                    style={{
                      minHeight: "var(--target-min-size)",
                      display: "flex",
                      alignItems: "center",
                      gap: 5,
                      cursor: "pointer",
                      userSelect: "none",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={detectSplits}
                      onChange={(e) => setDetectSplits(e.target.checked)}
                    />
                    <span
                      style={{
                        color: detectSplits ? "#fbbf24" : "inherit",
                        display: "flex",
                        alignItems: "center",
                        gap: 3,
                      }}
                    >
                      <GitFork size={11} /> Detect Splits & Routes
                    </span>
                  </label>
                </div>

                {showSavePrompt && (
                  <form
                    onSubmit={handleSaveTrace}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 6,
                      padding: "4px 8px",
                      background: "rgba(245, 158, 11, 0.1)",
                      border: "1px solid rgba(245, 158, 11, 0.25)",
                      borderRadius: 6,
                    }}
                  >
                    <LabeledField
                      label="Bookmark Name:"
                      labelStyle={{ fontSize: "0.6875rem", color: "#fbbf24" }}
                    >
                      {(fieldId) => (
                        <input
                          id={fieldId}
                          className="vibe-input"
                          style={{
                            width: "min(180px, 100%)",
                            fontSize: "0.6875rem",
                            padding: "3px 8px",
                          }}
                          placeholder="e.g. AuthToDBFlow"
                          value={saveName}
                          onChange={(e) => setSaveName(e.target.value)}
                        />
                      )}
                    </LabeledField>
                    <button
                      type="submit"
                      className="vibe-btn vibe-btn-sm"
                      style={{
                        background: "#f59e0b",
                        color: "#000",
                        fontWeight: 600,
                        fontSize: "11px",
                        padding: "4px 10px",
                      }}
                      disabled={!saveName.trim()}
                    >
                      Save
                    </button>
                    <IconButton
                      label="Cancel bookmark"
                      onClick={() => setShowSavePrompt(false)}
                      icon={<X size={13} />}
                      style={{
                        minWidth: "var(--target-min-size)",
                        minHeight: "var(--target-min-size)",
                        background: "transparent",
                        border: "none",
                        color: "rgba(255,255,255,0.6)",
                        cursor: "pointer",
                        padding: "4px",
                      }}
                    />
                  </form>
                )}

                <StatusRegion
                  politeness="assertive"
                  visuallyHidden={!traceError}
                  style={traceError ? { fontSize: "11px", color: "#f87171" } : undefined}
                >
                  {traceError || null}
                </StatusRegion>

                {/* Multi-Route Selector Tabs */}
                {activeTrace?.paths && activeTrace.paths.length > 1 && (
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 6,
                      paddingTop: 4,
                      borderTop: "1px solid rgba(255, 255, 255, 0.06)",
                    }}
                  >
                    <span style={{ fontSize: "11px", color: "var(--text-dim)", fontWeight: 600 }}>
                      Alternative Routes ({activeTrace.paths.length}):
                    </span>
                    <ToggleGroup
                      label="Alternative Routes"
                      className=""
                      style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}
                    >
                      {activeTrace.paths.map((p, idx) => {
                        const isSelected =
                          (activeTrace.activeRouteIndex ?? selectedRouteIdx) === idx;
                        const routeActiveClass =
                          idx === 1
                            ? "vibe-route-btn-active-2"
                            : idx === 2
                              ? "vibe-route-btn-active-3"
                              : "vibe-route-btn-active-1";
                        return (
                          <ToggleButton
                            key={p.map((h) => `${h.from_node.id}->${h.to_node.id}`).join("|")}
                            pressed={isSelected}
                            onClick={() => selectRoute(idx)}
                            className={`vibe-btn vibe-btn-sm vibe-route-btn ${isSelected ? routeActiveClass : ""}`}
                          >
                            Route {idx + 1} ({p.length} {p.length === 1 ? "hop" : "hops"})
                          </ToggleButton>
                        );
                      })}
                    </ToggleGroup>
                  </div>
                )}

                {/* Split Points Summary */}
                {activeTrace?.split_points && activeTrace.split_points.length > 0 && (
                  <div
                    style={{
                      fontSize: "11px",
                      color: "#fbbf24",
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      flexWrap: "wrap",
                      paddingTop: 4,
                    }}
                  >
                    <span style={{ fontWeight: 600 }}>
                      ⑂ {activeTrace.split_points.length} Branching Split(s):
                    </span>
                    {activeTrace.split_points.map((sp) => (
                      <Disclosure key={sp.node_id} portal closeOnEscape>
                        {({ triggerProps, panelProps, containerProps, renderPanel }) => (
                          <div {...containerProps} style={{ display: "inline-flex" }}>
                            <button
                              {...triggerProps}
                              className="vibe-split-pill-btn"
                              aria-label={`${sp.symbol_name} (${sp.total_outgoing_branches} calls) — show alternate branches`}
                            >
                              {sp.symbol_name} ({sp.total_outgoing_branches} calls)
                            </button>
                            {renderPanel(
                              <div {...panelProps} className="vibe-metadata-popover">
                                <div className="vibe-metadata-popover-title">
                                  Alternate branches out of {sp.symbol_name}
                                </div>
                                {sp.branch_names.length > 0 ? (
                                  <ScrollRegion
                                    aria-label={`Alternate branches for ${sp.symbol_name}`}
                                    style={{ maxHeight: 180, overflowY: "auto" }}
                                  >
                                    <ul className="vibe-metadata-popover-list">
                                      {sp.branch_names.map((branchName) => (
                                        <li key={branchName}>{branchName}</li>
                                      ))}
                                    </ul>
                                  </ScrollRegion>
                                ) : (
                                  <div style={{ color: "var(--text-dim)" }}>
                                    Splits into {sp.total_outgoing_branches} outgoing calls.
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </Disclosure>
                    ))}
                  </div>
                )}

                <StatusRegion
                  politeness="polite"
                  visuallyHidden={!activeTrace?.found}
                  style={
                    activeTrace?.found
                      ? {
                          fontSize: "11px",
                          color: "#6ee7b7",
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          flexWrap: "wrap",
                        }
                      : undefined
                  }
                >
                  {activeTrace?.found && (
                    <>
                      <strong>{activeTrace.hops.length} hop(s):</strong>
                      {activeTrace.hops.map((hop) => (
                        <span key={`${hop.step_index}-${hop.from_node.id}-${hop.to_node.id}`}>
                          #{hop.step_index} {hop.from_node.qualified_name || hop.from_node.name}
                          {hop.call_line ? `:L${hop.call_line}` : ""} →{" "}
                          {hop.to_node.qualified_name || hop.to_node.name}
                        </span>
                      ))}
                    </>
                  )}
                </StatusRegion>
              </div>
            )}
          </div>
        )}
      </Disclosure>
    </Panel>
  );
};
