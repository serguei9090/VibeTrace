import { Folder, RefreshCw } from "lucide-react";
import type React from "react";
import { DOCS_COPY } from "../../../lib/uiCopy";
import type { DocCatalog } from "../types";

interface CatalogCardProps {
  catalog: DocCatalog;
  onIndex: (catalogName: string, isGlobal: boolean) => Promise<void>;
  indexing: boolean;
}

export const CatalogCard: React.FC<CatalogCardProps> = ({ catalog, onIndex, indexing }) => {
  const isGlobal = catalog.scope === "global";

  return (
    <div
      style={{
        background: "rgba(20, 24, 38, 0.75)",
        border: "1px solid rgba(255, 255, 255, 0.08)",
        borderRadius: "8px",
        padding: "14px",
        display: "flex",
        flexDirection: "column",
        gap: "10px",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: "8px",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: "8px",
            minWidth: 0,
          }}
        >
          <span
            style={{
              fontSize: "0.875rem",
              fontWeight: 700,
              color: "var(--text-main)",
              overflowWrap: "anywhere",
            }}
          >
            {catalog.name}
          </span>
          <span
            style={{
              fontSize: "0.625rem",
              fontWeight: 700,
              padding: "2px 6px",
              borderRadius: "4px",
              letterSpacing: "0.05em",
              background: isGlobal ? "rgba(168, 85, 247, 0.2)" : "rgba(16, 185, 129, 0.2)",
              color: isGlobal ? "#c084fc" : "#34d399",
              border: `1px solid ${isGlobal ? "rgba(168, 85, 247, 0.4)" : "rgba(16, 185, 129, 0.4)"}`,
            }}
          >
            {DOCS_COPY.scopeLabels[catalog.scope]}
          </span>
        </div>

        <button
          type="button"
          disabled={indexing}
          aria-label={indexing ? `Indexing... ${catalog.name}` : `Re-Index ${catalog.name}`}
          onClick={() => onIndex(catalog.name, isGlobal)}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "5px",
            background: "rgba(99, 102, 241, 0.15)",
            border: "1px solid rgba(99, 102, 241, 0.3)",
            color: "#a5b4fc",
            padding: "4px 8px",
            borderRadius: "5px",
            fontSize: "0.6875rem",
            fontWeight: 600,
            cursor: indexing ? "not-allowed" : "pointer",
          }}
        >
          <RefreshCw size={12} className={indexing ? "spin" : ""} aria-hidden="true" />
          {indexing ? DOCS_COPY.refreshing : DOCS_COPY.refresh}
        </button>
      </div>

      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: "16px",
          fontSize: "0.75rem",
          color: "var(--text-dim)",
        }}
      >
        <span>
          <strong style={{ color: "var(--text-main)" }}>{catalog.doc_count}</strong>{" "}
          {DOCS_COPY.formatFileCount(catalog.doc_count)}
        </span>
        <span>
          <strong style={{ color: "var(--text-main)" }}>{catalog.chunk_count}</strong>{" "}
          {DOCS_COPY.formatSectionCount(catalog.chunk_count)}
        </span>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: "4px", minWidth: 0 }}>
        {catalog.paths.map((p) => (
          <div
            key={p}
            style={{
              display: "flex",
              alignItems: "center",
              gap: "6px",
              fontSize: "0.6875rem",
              color: "var(--text-muted)",
              minWidth: 0,
            }}
          >
            <Folder size={12} color="#6366f1" aria-hidden="true" style={{ flexShrink: 0 }} />
            <code
              style={{
                background: "rgba(0,0,0,0.3)",
                padding: "1px 4px",
                borderRadius: "3px",
                overflowWrap: "anywhere",
              }}
            >
              {p}
            </code>
          </div>
        ))}
      </div>
    </div>
  );
};
