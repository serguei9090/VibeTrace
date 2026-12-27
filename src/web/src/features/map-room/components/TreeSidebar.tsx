import axios from "axios";
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  FileCode,
  Folder,
  FolderOpen,
  FolderTree,
  PlusCircle,
  Sparkles,
} from "lucide-react";
import type React from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Disclosure,
  DrawerPanel,
  IconButton,
  SearchInput,
  StatusRegion,
  ToggleButton,
  ToggleGroup,
  useAnnouncer,
} from "../../../components/ui";
import type { GraphData, RawGraphEdge, RawGraphNode } from "../types";
import { buildFileTree } from "../utils/treeHierarchy";

interface TreeSidebarProps {
  id?: string;
  apiUrl?: string;
  lastUpdate?: string;
  isOpen: boolean;
  onClose: () => void;
  returnFocusRef?: React.RefObject<HTMLElement | null>;
  rawNodes: RawGraphNode[];
  rawEdges: RawGraphEdge[];
  revealedNodeIds: Set<string>;
  onToggleNodeVisibility: (id: string) => void;
  onFocusNode: (id: string) => void;
  onExpandNodeConnections: (id: string) => void;
  onResetToRoots: () => void;
  showAnonymous: boolean;
  onToggleAnonymous: (val: boolean) => void;
  buildTreeFn?: typeof buildFileTree;
}

const KIND_COLORS: Record<string, string> = {
  endpoint: "#f59e0b",
  class: "#a855f7",
  interface: "#10b981",
  struct: "#06b6d4",
  function: "#6366f1",
  variable: "#94a3b8",
  module: "#38bdf8",
  trait: "#34d399",
  impl: "#c084fc",
  enum: "#fb923c",
};

export const TreeSidebar: React.FC<TreeSidebarProps> = ({
  id,
  apiUrl,
  lastUpdate,
  isOpen,
  onClose,
  returnFocusRef,
  rawNodes,
  rawEdges,
  revealedNodeIds,
  onToggleNodeVisibility,
  onFocusNode,
  onExpandNodeConnections,
  onResetToRoots,
  showAnonymous,
  onToggleAnonymous,
  buildTreeFn = buildFileTree,
}) => {
  const [searchTerm, setSearchTerm] = useState("");
  const [kindFilter, setKindFilter] = useState("all");
  const [collapsedDirs, setCollapsedDirs] = useState<Set<string>>(new Set());
  const [collapsedFiles, setCollapsedFiles] = useState<Set<string>>(new Set());
  const [summaryNodes, setSummaryNodes] = useState<RawGraphNode[] | null>(null);
  const lastFetchedKeyRef = useRef("");
  const { announce, clear } = useAnnouncer();
  const prevFilterKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (!isOpen || !apiUrl) return;
    const fetchKey = `${apiUrl}|${showAnonymous}|${lastUpdate ?? ""}`;
    if (lastFetchedKeyRef.current === fetchKey) return;
    let cancelled = false;
    axios
      .get<GraphData>(`${apiUrl}/api/graph`, {
        params: { mode: "summary", show_anonymous: showAnonymous },
      })
      .then((res) => {
        if (!cancelled && Array.isArray(res.data?.nodes)) {
          lastFetchedKeyRef.current = fetchKey;
          setSummaryNodes(res.data.nodes);
        }
      })
      .catch(() => {
        // Fallback to rawNodes if summary endpoint is unreachable
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, apiUrl, showAnonymous, lastUpdate]);

  const effectiveNodes = summaryNodes && summaryNodes.length > 0 ? summaryNodes : rawNodes;

  const tree = useMemo(() => {
    if (!isOpen) return [];
    return buildTreeFn(
      effectiveNodes,
      rawEdges,
      revealedNodeIds,
      searchTerm,
      kindFilter,
      showAnonymous
    );
  }, [
    isOpen,
    buildTreeFn,
    effectiveNodes,
    rawEdges,
    revealedNodeIds,
    searchTerm,
    kindFilter,
    showAnonymous,
  ]);

  const totalVisibleCount = useMemo(() => {
    let count = 0;
    for (const dir of tree) {
      for (const file of dir.files) {
        count += file.symbols.length;
      }
    }
    return count;
  }, [tree]);

  useEffect(() => {
    const filterKey = `${searchTerm}|${kindFilter}|${showAnonymous}`;
    if (!isOpen) {
      prevFilterKeyRef.current = null;
      return;
    }
    if (prevFilterKeyRef.current === null) {
      prevFilterKeyRef.current = filterKey;
      return;
    }
    if (prevFilterKeyRef.current === filterKey) {
      return;
    }
    prevFilterKeyRef.current = filterKey;

    if (totalVisibleCount === 0) {
      clear("polite");
      return;
    }

    announce(
      `${totalVisibleCount} ${totalVisibleCount === 1 ? "symbol" : "symbols"} shown in Code Hierarchy`,
      { politeness: "polite", debounceMs: 350 }
    );
  }, [isOpen, searchTerm, kindFilter, showAnonymous, totalVisibleCount, announce, clear]);
  const toggleDir = (dirPath: string) => {
    setCollapsedDirs((prev) => {
      const next = new Set(prev);
      if (next.has(dirPath)) next.delete(dirPath);
      else next.add(dirPath);
      return next;
    });
  };

  const toggleFile = (filePath: string) => {
    setCollapsedFiles((prev) => {
      const next = new Set(prev);
      if (next.has(filePath)) next.delete(filePath);
      else next.add(filePath);
      return next;
    });
  };

  return (
    <DrawerPanel
      open={isOpen}
      onClose={onClose}
      variant="complementary"
      id={id}
      title="Code Hierarchy"
      titleIcon={<FolderTree size={16} color="#6366f1" />}
      titleBadge={
        <span
          style={{
            fontSize: "11px",
            padding: "1px 6px",
            borderRadius: "4px",
            background: "rgba(99, 102, 241, 0.15)",
            color: "#a5b4fc",
            fontWeight: 600,
          }}
        >
          {totalVisibleCount}
        </span>
      }
      closeLabel="Close Hierarchy Sidebar"
      closeIcon={<ChevronLeft size={16} />}
      closeButtonClassName="vibe-btn vibe-btn-icon-sm"
      className="tree-sidebar glass-panel"
      headerClassName="tree-sidebar-header"
      returnFocusRef={returnFocusRef}
    >
      {/* Search Input */}
      <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--border-color)" }}>
        <SearchInput
          label="Filter files or symbols"
          placeholder="Filter files or symbols..."
          clearLabel="Clear hierarchy filter"
          value={searchTerm}
          onChange={setSearchTerm}
          iconSize={14}
          inputStyle={{ paddingLeft: "32px", height: "32px", fontSize: "12px" }}
        />

        {/* Quick Filter Chips */}
        <ToggleGroup
          label="Symbol kind filter"
          className=""
          style={{ display: "flex", gap: 5, marginTop: 8, overflowX: "auto" }}
        >
          {[
            { id: "all", label: "All" },
            { id: "endpoint", label: "Endpoints" },
            { id: "class", label: "Classes" },
            { id: "function", label: "Functions" },
          ].map((chip) => (
            <ToggleButton
              key={chip.id}
              pressed={kindFilter === chip.id}
              onClick={() => setKindFilter(chip.id)}
              className={`vibe-btn vibe-btn-sm ${kindFilter === chip.id ? "vibe-btn-active" : ""}`}
              style={{ padding: "2px 8px", fontSize: "11px", height: "24px" }}
            >
              {chip.label}
            </ToggleButton>
          ))}
        </ToggleGroup>
      </div>

      {/* Tree Content */}
      <div className="tree-sidebar-body">
        <StatusRegion
          politeness="polite"
          visuallyHidden={tree.length > 0}
          style={
            tree.length === 0
              ? {
                  padding: 24,
                  textAlign: "center",
                  color: "var(--text-dim)",
                  fontSize: "12px",
                }
              : undefined
          }
        >
          {tree.length === 0 ? "No symbols match current filter." : null}
        </StatusRegion>
        {tree.length > 0 &&
          tree.map((dir) => {
            const isDirCollapsed = collapsedDirs.has(dir.dirPath);
            return (
              <Disclosure
                key={dir.dirPath}
                open={!isDirCollapsed}
                onOpenChange={() => toggleDir(dir.dirPath)}
                closeOnEscape={false}
              >
                {({
                  open: isDirOpen,
                  triggerProps: dirTriggerProps,
                  panelProps: dirPanelProps,
                }) => (
                  <div className="tree-dir-group">
                    <button {...dirTriggerProps} className="tree-dir-header">
                      {isDirOpen ? (
                        <ChevronDown size={14} aria-hidden="true" />
                      ) : (
                        <ChevronRight size={14} aria-hidden="true" />
                      )}
                      {isDirOpen ? (
                        <FolderOpen size={14} color="#818cf8" aria-hidden="true" />
                      ) : (
                        <Folder size={14} color="#a5b4fc" aria-hidden="true" />
                      )}
                      <span className="tree-dir-name" title={dir.dirPath}>
                        {dir.dirPath}
                      </span>
                      <span className="tree-count-badge">
                        {dir.files.reduce((acc, f) => acc + f.symbols.length, 0)}
                      </span>
                    </button>

                    {isDirOpen && (
                      <div {...dirPanelProps} className="tree-dir-children">
                        {dir.files.map((file) => {
                          const isFileCollapsed = collapsedFiles.has(file.filePath);
                          return (
                            <Disclosure
                              key={file.filePath}
                              open={!isFileCollapsed}
                              onOpenChange={() => toggleFile(file.filePath)}
                              closeOnEscape={false}
                            >
                              {({
                                open: isFileOpen,
                                triggerProps: fileTriggerProps,
                                panelProps: filePanelProps,
                              }) => (
                                <div className="tree-file-group">
                                  <button {...fileTriggerProps} className="tree-file-header">
                                    {isFileOpen ? (
                                      <ChevronDown size={12} aria-hidden="true" />
                                    ) : (
                                      <ChevronRight size={12} aria-hidden="true" />
                                    )}
                                    <FileCode size={13} color="#94a3b8" aria-hidden="true" />
                                    <span className="tree-file-name" title={file.fileName}>
                                      {file.fileName}
                                    </span>
                                    <span className="tree-count-badge">{file.symbols.length}</span>
                                  </button>

                                  {isFileOpen && (
                                    <div {...filePanelProps} className="tree-symbol-list">
                                      {file.symbols.map((sym) => {
                                        const kindColor = KIND_COLORS[sym.kind] || "#818cf8";
                                        return (
                                          <div
                                            key={sym.id}
                                            className={`tree-symbol-row ${sym.isVisible ? "is-visible" : ""}`}
                                          >
                                            <span
                                              className="symbol-kind-dot"
                                              style={{ backgroundColor: kindColor }}
                                              title={sym.kind}
                                            />
                                            <button
                                              type="button"
                                              className="symbol-info-btn"
                                              onClick={() => onFocusNode(sym.id)}
                                              title={`Focus ${sym.qualified_name || sym.name}`}
                                            >
                                              <span
                                                className="symbol-name"
                                                title={sym.qualified_name || sym.name}
                                              >
                                                {sym.name}
                                              </span>
                                              <span className="symbol-meta">
                                                L{sym.start_line} • {sym.inDegree} in •{" "}
                                                {sym.outDegree} out
                                              </span>
                                            </button>

                                            <div className="symbol-actions">
                                              <IconButton
                                                label={
                                                  sym.isVisible
                                                    ? `Hide ${sym.name} on canvas`
                                                    : `Show ${sym.name} on canvas`
                                                }
                                                pressed={sym.isVisible}
                                                className="tree-action-btn"
                                                onClick={(e) => {
                                                  e.stopPropagation();
                                                  onToggleNodeVisibility(sym.id);
                                                }}
                                                icon={
                                                  sym.isVisible ? (
                                                    <Eye size={12} color="#10b981" />
                                                  ) : (
                                                    <EyeOff size={12} color="#64748b" />
                                                  )
                                                }
                                              />
                                              <IconButton
                                                label={`Expand connections for ${sym.name}`}
                                                className="tree-action-btn"
                                                onClick={(e) => {
                                                  e.stopPropagation();
                                                  onExpandNodeConnections(sym.id);
                                                }}
                                                icon={<PlusCircle size={12} color="#818cf8" />}
                                              />
                                            </div>
                                          </div>
                                        );
                                      })}
                                    </div>
                                  )}
                                </div>
                              )}
                            </Disclosure>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </Disclosure>
            );
          })}
      </div>

      {/* Sidebar Footer Controls */}
      <div className="tree-sidebar-footer">
        <label
          style={{
            minHeight: "var(--target-min-size)",
            display: "flex",
            alignItems: "center",
            gap: 6,
            fontSize: "11px",
            color: "var(--text-dim)",
            cursor: "pointer",
          }}
        >
          <input
            type="checkbox"
            checked={showAnonymous}
            onChange={(e) => onToggleAnonymous(e.target.checked)}
          />
          <span>Show Anonymous Closures</span>
        </label>
        <button
          type="button"
          className="vibe-btn vibe-btn-sm"
          onClick={onResetToRoots}
          title="Reset canvas back to root entrypoints"
        >
          <Sparkles size={12} />
          Reset to Roots
        </button>
      </div>
    </DrawerPanel>
  );
};
