import axios from "axios";
import { BookOpen, Layers, RefreshCw, Search } from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useState } from "react";
import {
  AccessibleTabPanel,
  getTabElementId,
  getTabPanelElementId,
  SearchInput,
  ToggleButton,
  ToggleGroup,
} from "../../../components/ui";
import type { DocCatalog, DocChunk } from "../types";
import { CatalogCard } from "./CatalogCard";
import { DocChunkCard } from "./DocChunkCard";

interface DocsWorkspaceViewProps {
  apiUrl: string;
}

type ScopeType = "local" | "global" | "all";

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
        setSearchResults(cachedSearches.get(key) || []);
        setHasSearched(true);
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
      } catch (err) {
        console.error("Failed to execute docs search:", err);
        setSearchResults([]);
      } finally {
        setSearching(false);
      }
    },
    [apiUrl]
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

  return (
    <main
      aria-label="Documentation RAG Workspace"
      style={{
        position: "absolute",
        top: 86,
        left: 16,
        right: 16,
        bottom: 16,
        display: "flex",
        overflow: "hidden",
      }}
    >
      <AccessibleTabPanel
        id={getTabPanelElementId("workspace", "docs")}
        labelledBy={getTabElementId("workspace", "docs")}
        style={{
          flex: 1,
          display: "grid",
          gridTemplateColumns: "360px 1fr",
          gap: 16,
          overflow: "hidden",
        }}
      >
        {/* Left Pane: Catalogs & Sync Manager */}
        <aside
          className="glass-panel"
          style={{
            display: "flex",
            flexDirection: "column",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              padding: "16px 18px",
              borderBottom: "1px solid var(--border-color)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Layers size={17} color="#a855f7" />
              <strong style={{ fontSize: 13.5 }}>RAG Catalogs ({catalogs.length})</strong>
            </div>
            <button
              type="button"
              className="vibe-btn vibe-btn-sm vibe-btn-primary"
              onClick={() => handleIndexCatalog()}
              disabled={indexingCatalog !== null}
            >
              <RefreshCw size={12} className={indexingCatalog === "ALL" ? "spin" : ""} />
              Sync All
            </button>
          </div>

          <div
            style={{
              flex: 1,
              overflowY: "auto",
              padding: 14,
              display: "flex",
              flexDirection: "column",
              gap: 10,
            }}
          >
            {loadingCatalogs && (
              <div style={{ fontSize: 12, color: "var(--text-dim)", textAlign: "center" }}>
                Loading catalogs...
              </div>
            )}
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
        <section
          className="glass-panel"
          style={{
            display: "flex",
            flexDirection: "column",
            overflow: "hidden",
          }}
        >
          <form
            onSubmit={handleSearch}
            style={{
              padding: "14px 18px",
              borderBottom: "1px solid var(--border-color)",
              display: "flex",
              alignItems: "center",
              gap: 12,
              background: "rgba(0, 0, 0, 0.2)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <BookOpen size={18} color="#6366f1" aria-hidden="true" />
              <h1 style={{ margin: 0, fontSize: 14, fontWeight: 700, whiteSpace: "nowrap" }}>
                Documentation RAG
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
              containerStyle={{ flex: 1 }}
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
                  {sc.toUpperCase()}
                </ToggleButton>
              ))}
            </ToggleGroup>

            <button
              type="submit"
              className="vibe-btn vibe-btn-primary"
              disabled={searching || !searchQuery.trim()}
            >
              <Search size={14} />
              {searching ? "Searching..." : "Search"}
            </button>
          </form>

          <div
            style={{
              flex: 1,
              overflowY: "auto",
              padding: 18,
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(420px, 1fr))",
              gap: 14,
              alignContent: "start",
            }}
          >
            {searchResults.map((chunk) => (
              <DocChunkCard key={chunk.id} chunk={chunk} />
            ))}

            {hasSearched && searchResults.length === 0 && !searching && (
              <div
                style={{
                  gridColumn: "1 / -1",
                  textAlign: "center",
                  color: "var(--text-muted)",
                  fontSize: 13,
                  padding: "48px 0",
                }}
              >
                No documentation chunks matched "{searchQuery}" in {searchScope.toUpperCase()}{" "}
                scope.
              </div>
            )}
          </div>
        </section>
      </AccessibleTabPanel>
    </main>
  );
};
