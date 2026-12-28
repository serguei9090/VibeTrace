import axios from "axios";
import { BookOpen, Layers, RefreshCw, Search } from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useState } from "react";
import {
  AccessibleTabPanel,
  getTabElementId,
  getTabPanelElementId,
  SearchInput,
  StatusRegion,
  ToggleButton,
  ToggleGroup,
  useAnnouncer,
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
  const { announce } = useAnnouncer();

  const fetchCatalogs = useCallback(
    async (force = false) => {
      if (!force && cachedCatalogs) {
        setCatalogs(cachedCatalogs);
        return;
      }
      try {
        setLoadingCatalogs(true);
        const res = await axios.get<DocCatalog[]>(`${apiUrl}/api/docs/catalogs`);
        cachedCatalogs = res.data;
        setCatalogs(res.data);
      } catch (err) {
        console.error("Failed to fetch doc catalogs:", err);
        setCatalogs([]);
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
        setSearchResults(cached);
        setHasSearched(true);
        if (cached.length > 0) {
          announce(DOCS_COPY.formatSearchAnnouncement(cached.length, queryText.trim(), scopeVal), {
            politeness: "polite",
            debounceMs: 350,
          });
        }
        return;
      }
      try {
        setSearching(true);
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
          announce(
            DOCS_COPY.formatSearchAnnouncement(res.data.length, queryText.trim(), scopeVal),
            {
              politeness: "polite",
              debounceMs: 350,
            }
          );
        }
      } catch (err) {
        console.error("Failed to execute docs search:", err);
        setSearchResults([]);
      } finally {
        setSearching(false);
      }
    },
    [apiUrl, announce]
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
    try {
      setIndexingCatalog(targetKey);
      await axios.post(`${apiUrl}/api/docs/index`, {
        catalog: catalogName || null,
        global_scope: isGlobal,
        force: false,
      });
      cachedCatalogs = null;
      cachedSearches.clear();
      await fetchCatalogs(true);
    } catch (err) {
      console.error("Failed to index doc catalog:", err);
    } finally {
      setIndexingCatalog(null);
    }
  };

  const resultScores = searchResults.map((chunk) => chunk.score);

  return (
    <main aria-label={DOCS_COPY.workspaceAriaLabel} className="docs-workspace-main">
      <AccessibleTabPanel
        id={getTabPanelElementId("workspace", "docs")}
        labelledBy={getTabElementId("workspace", "docs")}
        className="docs-workspace-grid"
      >
        {/* Left Pane: Doc Libraries & Refresh Manager */}
        <aside className="glass-panel docs-catalogs-pane">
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
              <strong style={{ fontSize: "0.84375rem" }}>
                {DOCS_COPY.librariesHeading} ({catalogs.length})
              </strong>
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
            {catalogs.map((cat) => (
              <CatalogCard
                key={`${cat.scope}-${cat.name}`}
                catalog={cat}
                indexing={indexingCatalog === cat.name || indexingCatalog === "ALL"}
                onIndex={(name, isGlobal) => handleIndexCatalog(name, isGlobal)}
              />
            ))}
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

          <div className="docs-chunks-grid">
            {searchResults.map((chunk) => (
              <DocChunkCard key={chunk.id} chunk={chunk} allScores={resultScores} />
            ))}

            <StatusRegion
              politeness="polite"
              visuallyHidden={!(hasSearched && searchResults.length === 0 && !searching)}
              style={
                hasSearched && searchResults.length === 0 && !searching
                  ? {
                      gridColumn: "1 / -1",
                      textAlign: "center",
                      color: "var(--text-muted)",
                      fontSize: 13,
                      padding: "48px 0",
                    }
                  : undefined
              }
            >
              {hasSearched && searchResults.length === 0 && !searching ? (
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
