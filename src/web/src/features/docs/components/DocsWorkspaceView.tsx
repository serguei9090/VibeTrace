import axios from "axios";
import { BookOpen, Layers, RefreshCw, Search } from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useId, useState } from "react";
import {
  AccessibleTabPanel,
  extractErrorMessage,
  getTabElementId,
  getTabPanelElementId,
  SearchInput,
  StatusRegion,
  ToggleButton,
  ToggleGroup,
  useActionFeedback,
} from "../../../components/ui";
import { DOCS_COPY, type DocScopeKey } from "../../../lib/uiCopy";
import type { DocCatalog, DocChunk } from "../types";
import { CatalogCard } from "./CatalogCard";
import { DocChunkCard } from "./DocChunkCard";

interface DocsWorkspaceViewProps {
  apiUrl: string;
}

type ScopeType = DocScopeKey;

let cachedCatalogs: DocCatalog[] | null = null;
const cachedSearches = new Map<string, DocChunk[]>();

export const DocsWorkspaceView: React.FC<DocsWorkspaceViewProps> = ({ apiUrl }) => {
  const [searchQuery, setSearchQuery] = useState("architecture");
  const [searchScope, setSearchScope] = useState<ScopeType>("all");
  const [searchResults, setSearchResults] = useState<DocChunk[]>(
    () => cachedSearches.get("architecture:all") || []
  );
  const [searching, setSearching] = useState(false);
  const [hasSearched, setHasSearched] = useState(() => cachedSearches.has("architecture:all"));

  const [catalogs, setCatalogs] = useState<DocCatalog[]>(() => cachedCatalogs || []);
  const [loadingCatalogs, setLoadingCatalogs] = useState(false);
  const [indexingCatalog, setIndexingCatalog] = useState<string | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const { announcePolite, runAction } = useActionFeedback();
  const catalogsHeadingId = useId();

  const fetchCatalogs = useCallback(
    async (force = false) => {
      if (!force && cachedCatalogs) {
        setCatalogError(null);
        setCatalogs(cachedCatalogs);
        return;
      }
      try {
        setLoadingCatalogs(true);
        setCatalogError(null);
        const res = await axios.get<DocCatalog[]>(`${apiUrl}/api/docs/catalogs`);
        cachedCatalogs = res.data;
        setCatalogs(res.data);
      } catch (err) {
        console.error("Failed to fetch doc catalogs:", err);
        setCatalogs([]);
        setCatalogError(extractErrorMessage(err, "Failed to load documentation catalogs."));
      } finally {
        setLoadingCatalogs(false);
      }
    },
    [apiUrl]
  );

  const executeSearch = useCallback(
    async (queryText: string, scopeVal: ScopeType, force = false) => {
      if (!queryText.trim()) return;
      const key = `${queryText.trim()}:${scopeVal}`;
      if (!force && cachedSearches.has(key)) {
        const cached = cachedSearches.get(key) || [];
        setSearchError(null);
        setSearchResults(cached);
        setHasSearched(true);
        if (cached.length > 0) {
          announcePolite(
            DOCS_COPY.formatSearchAnnouncement(cached.length, queryText.trim(), scopeVal),
            350
          );
        }
        return;
      }
      try {
        setSearching(true);
        setSearchError(null);
        setHasSearched(true);
        const res = await axios.get<DocChunk[]>(`${apiUrl}/api/docs/search`, {
          params: {
            q: queryText.trim(),
            scope: scopeVal,
            limit: 16,
          },
        });
        cachedSearches.set(key, res.data);
        setSearchResults(res.data);
        if (res.data.length > 0) {
          announcePolite(
            DOCS_COPY.formatSearchAnnouncement(res.data.length, queryText.trim(), scopeVal),
            350
          );
        }
      } catch (err) {
        console.error("Failed to execute docs search:", err);
        setSearchResults([]);
        setSearchError(extractErrorMessage(err, "Documentation search failed."));
      } finally {
        setSearching(false);
      }
    },
    [apiUrl, announcePolite]
  );

  useEffect(() => {
    fetchCatalogs();
    executeSearch("architecture", "all");
  }, [fetchCatalogs, executeSearch]);

  const handleSearch = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    executeSearch(searchQuery, searchScope, true);
  };

  const handleIndexCatalog = async (catalogName?: string, isGlobal = false) => {
    const targetKey = catalogName || "ALL";
    setIndexingCatalog(targetKey);
    setCatalogError(null);
    try {
      await runAction(
        async () => {
          await axios.post(`${apiUrl}/api/docs/index`, {
            catalog: catalogName || null,
            global_scope: isGlobal,
            force: false,
          });
          cachedCatalogs = null;
          cachedSearches.clear();
          await fetchCatalogs(true);
        },
        {
          pending: catalogName
            ? `Indexing ${catalogName} catalog...`
            : "Syncing all documentation catalogs...",
          success: catalogName
            ? `Indexed ${catalogName} catalog.`
            : "Synced all documentation catalogs.",
          announceError: false,
          onError: (err, msg) => {
            console.error("Failed to index doc catalog:", err);
            setCatalogError(
              catalogName
                ? `Failed to index ${catalogName}: ${msg}`
                : `Failed to sync catalogs: ${msg}`
            );
          },
        }
      );
    } finally {
      setIndexingCatalog(null);
    }
  };

  const resultScores = searchResults.map((chunk) => chunk.score);

  return (
    <main
      id="main-content"
      tabIndex={-1}
      aria-label={DOCS_COPY.workspaceAriaLabel}
      className="docs-workspace-main"
    >
      <AccessibleTabPanel
        id={getTabPanelElementId("workspace", "docs")}
        labelledBy={getTabElementId("workspace", "docs")}
        className="docs-workspace-grid"
      >
        {/* Left Pane: Doc Libraries & Refresh Manager */}
        <aside aria-labelledby={catalogsHeadingId} className="glass-panel docs-catalogs-pane">
          <div
            style={{
              padding: "16px 18px",
              borderBottom: "1px solid var(--border-color)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 8,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
              <Layers size={17} color="#a855f7" aria-hidden="true" style={{ flexShrink: 0 }} />
              <h2
                id={catalogsHeadingId}
                style={{ margin: 0, fontSize: "0.84375rem", fontWeight: 700 }}
              >
                {DOCS_COPY.librariesHeading} ({catalogs.length})
              </h2>
            </div>
            <button
              type="button"
              className="vibe-btn vibe-btn-sm vibe-btn-primary"
              onClick={() => handleIndexCatalog()}
              disabled={indexingCatalog !== null}
            >
              <RefreshCw
                size={12}
                className={indexingCatalog === "ALL" ? "spin" : ""}
                aria-hidden="true"
              />
              {DOCS_COPY.refreshAll}
            </button>
          </div>

          <div
            style={{
              flex: 1,
              padding: 14,
              display: "flex",
              flexDirection: "column",
              gap: 10,
              minWidth: 0,
            }}
          >
            <StatusRegion
              politeness="assertive"
              visuallyHidden={!catalogError}
              style={
                catalogError
                  ? {
                      padding: "8px 10px",
                      borderRadius: 8,
                      background: "rgba(239, 68, 68, 0.15)",
                      border: "1px solid rgba(239, 68, 68, 0.4)",
                      color: "#fca5a5",
                      fontSize: "0.75rem",
                    }
                  : undefined
              }
            >
              {catalogError || null}
            </StatusRegion>
            <StatusRegion
              politeness="polite"
              visuallyHidden={!loadingCatalogs}
              style={
                loadingCatalogs
                  ? { fontSize: "0.75rem", color: "var(--text-dim)", textAlign: "center" }
                  : undefined
              }
            >
              {loadingCatalogs ? DOCS_COPY.loadingLibraries : null}
            </StatusRegion>
            {catalogs.length > 0 && (
              <ul
                // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                role="list"
                className="vibe-semantic-list"
                aria-labelledby={catalogsHeadingId}
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                  minWidth: 0,
                }}
              >
                {catalogs.map((cat) => (
                  <li key={`${cat.scope}-${cat.name}`}>
                    <CatalogCard
                      catalog={cat}
                      indexing={indexingCatalog === cat.name || indexingCatalog === "ALL"}
                      onIndex={(name, isGlobal) => handleIndexCatalog(name, isGlobal)}
                    />
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>

        {/* Right Pane: Semantic Search & Full-Width Chunk Reader */}
        <section className="glass-panel docs-search-pane">
          <form onSubmit={handleSearch} className="docs-search-form">
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
              <BookOpen size={18} color="#6366f1" aria-hidden="true" style={{ flexShrink: 0 }} />
              <h1 style={{ margin: 0, fontSize: "0.875rem", fontWeight: 700 }}>
                {DOCS_COPY.searchHeading}
              </h1>
            </div>

            <SearchInput
              label="Search documentation"
              placeholder="Search architecture docs, ADRs, security guides, or API contracts..."
              clearLabel="Clear documentation search"
              value={searchQuery}
              onChange={setSearchQuery}
              iconSize={15}
              iconStyle={{ left: 12 }}
              containerClassName="docs-search-input"
              inputStyle={{ maxWidth: "none" }}
            />

            <ToggleGroup label="Documentation Search Scope">
              {(["all", "local", "global"] as ScopeType[]).map((sc) => (
                <ToggleButton
                  key={sc}
                  pressed={searchScope === sc}
                  className={`vibe-segment-btn ${searchScope === sc ? "active" : ""}`}
                  onClick={() => {
                    setSearchScope(sc);
                    executeSearch(searchQuery, sc);
                  }}
                >
                  {DOCS_COPY.scopeLabels[sc]}
                </ToggleButton>
              ))}
            </ToggleGroup>

            <button
              type="submit"
              className="vibe-btn vibe-btn-primary"
              disabled={searching || !searchQuery.trim()}
            >
              <Search size={14} aria-hidden="true" />
              {searching ? "Searching..." : "Search"}
            </button>
          </form>

          <div className="docs-chunks-container">
            <StatusRegion
              politeness="assertive"
              visuallyHidden={!searchError}
              style={
                searchError
                  ? {
                      padding: "10px 14px",
                      borderRadius: 8,
                      background: "rgba(239, 68, 68, 0.15)",
                      border: "1px solid rgba(239, 68, 68, 0.4)",
                      color: "#fca5a5",
                      fontSize: "0.8125rem",
                    }
                  : undefined
              }
            >
              {searchError || null}
            </StatusRegion>

            {searchResults.length > 0 && (
              <ul
                // biome-ignore lint/a11y/noRedundantRoles: Preserve list semantics in WebKit/Safari when list-style: none is applied
                role="list"
                className="docs-chunks-grid vibe-semantic-list"
                aria-label="Documentation search results"
              >
                {searchResults.map((chunk) => (
                  <li key={chunk.id}>
                    <DocChunkCard chunk={chunk} allScores={resultScores} />
                  </li>
                ))}
              </ul>
            )}

            <StatusRegion
              politeness="polite"
              visuallyHidden={
                !(hasSearched && searchResults.length === 0 && !searching && !searchError)
              }
              style={
                hasSearched && searchResults.length === 0 && !searching && !searchError
                  ? {
                      textAlign: "center",
                      color: "var(--text-muted)",
                      fontSize: 13,
                      padding: "48px 0",
                    }
                  : undefined
              }
            >
              {hasSearched && searchResults.length === 0 && !searching && !searchError ? (
                <div>
                  <div style={{ color: "var(--text-main)", fontWeight: 600, marginBottom: 4 }}>
                    {DOCS_COPY.emptyStateTitle}
                  </div>
                  <div>{DOCS_COPY.emptyStateHint}</div>
                </div>
              ) : null}
            </StatusRegion>
          </div>
        </section>
      </AccessibleTabPanel>
    </main>
  );
};
