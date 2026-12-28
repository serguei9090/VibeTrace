import { AlertTriangle, Database, FilterX, RefreshCw, RotateCcw, X } from "lucide-react";
import type React from "react";
import { useEffect, useMemo, useState } from "react";
import { StatusRegion, useAnnouncer } from "../../../components/ui";

export interface StatusOverlaysProps {
  loading: boolean;
  error: string | null;
  nodeCount: number;
  totalNodesCount: number;
  hasLoaded: boolean;
  isEmptyDatabase: boolean;
  isFilterEmpty: boolean;
  apiUrl: string;
  isSidebarOpen?: boolean;
  onRetry: () => void;
  onResetFilters: () => void;
  onOpenDocs?: () => void;
  onDismissError?: () => void;
}

function formatApiHost(apiUrl: string): string {
  try {
    const parsed = new URL(apiUrl);
    return parsed.host || apiUrl;
  } catch {
    return apiUrl.replace(/^https?:\/\//, "") || "localhost:8000";
  }
}

export const StatusOverlays: React.FC<StatusOverlaysProps> = ({
  loading,
  error,
  nodeCount,
  totalNodesCount,
  hasLoaded,
  isEmptyDatabase,
  isFilterEmpty,
  apiUrl,
  isSidebarOpen = false,
  onRetry,
  onResetFilters,
  onOpenDocs,
  onDismissError,
}) => {
  const { announce } = useAnnouncer();
  const [dismissedError, setDismissedError] = useState<string | null>(null);

  const apiHost = useMemo(() => formatApiHost(apiUrl), [apiUrl]);

  useEffect(() => {
    if (error) {
      setDismissedError(null);
      announce(`Error: ${error}`, { politeness: "assertive" });
    }
  }, [error, announce]);

  useEffect(() => {
    if (!loading && nodeCount === 0 && !error) {
      if (isEmptyDatabase) {
        announce("Workspace not indexed yet. Run vibetrace index to populate the graph.", {
          politeness: "polite",
        });
      } else if (isFilterEmpty && hasLoaded && totalNodesCount > 0) {
        announce("No symbols match the active filters. Reset filters to restore the graph.", {
          politeness: "polite",
        });
      }
    }
  }, [
    loading,
    nodeCount,
    error,
    isEmptyDatabase,
    isFilterEmpty,
    hasLoaded,
    totalNodesCount,
    announce,
  ]);

  const showCenteredError = !loading && nodeCount === 0 && Boolean(error);
  const showCenteredEmptyDb = !loading && nodeCount === 0 && !error && isEmptyDatabase;
  const showCenteredFilterEmpty =
    !loading &&
    nodeCount === 0 &&
    !error &&
    !isEmptyDatabase &&
    isFilterEmpty &&
    hasLoaded &&
    totalNodesCount > 0;
  const showFloatingAlert = !loading && nodeCount > 0 && Boolean(error) && dismissedError !== error;

  const handleDismiss = () => {
    setDismissedError(error);
    onDismissError?.();
  };

  return (
    <div className="vibe-overlay-layer" data-testid="map-room-overlay-layer">
      <StatusRegion
        politeness="polite"
        visuallyHidden={!loading}
        className={loading ? "vibe-loading-overlay" : undefined}
      >
        {loading && (
          <>
            <RefreshCw
              size={48}
              className="spin"
              style={{ color: "#6366f1", marginBottom: 16 }}
              aria-hidden="true"
            />
            <div style={{ fontSize: "18px", fontWeight: 600 }}>Syncing VibeTrace...</div>
            <div style={{ fontSize: "14px", opacity: 0.72, marginTop: 4 }}>
              Parsing AST &amp; building relationships
            </div>
          </>
        )}
      </StatusRegion>

      {showCenteredError && (
        <div className="vibe-recovery-backdrop">
          <section
            className="vibe-recovery-card is-error"
            role="alert"
            data-testid="recovery-card-error"
          >
            <div className="vibe-recovery-icon is-error" aria-hidden="true">
              <AlertTriangle size={24} />
            </div>
            <h2 className="vibe-recovery-title">Unable to connect to VibeTrace backend</h2>
            <p className="vibe-recovery-desc">
              {error} while fetching the architecture graph. Start the local VibeTrace API server
              and retry.
            </p>
            <div className="vibe-recovery-code">
              <code>Check that the backend is running on {apiHost}</code>
              <code className="vibe-recovery-code-sub">Run: vibetrace serve</code>
            </div>
            <div className="vibe-recovery-actions">
              <button type="button" onClick={onRetry} className="vibe-btn vibe-btn-primary">
                <RefreshCw size={14} aria-hidden="true" />
                <span>Retry Connection</span>
              </button>
              {onOpenDocs && (
                <button type="button" onClick={onOpenDocs} className="vibe-btn">
                  Check Docs
                </button>
              )}
            </div>
          </section>
        </div>
      )}

      {showCenteredEmptyDb && (
        <div className="vibe-recovery-backdrop">
          <section
            className="vibe-recovery-card is-info"
            role="status"
            data-testid="recovery-card-empty-db"
          >
            <div className="vibe-recovery-icon is-info" aria-hidden="true">
              <Database size={24} />
            </div>
            <h2 className="vibe-recovery-title">Workspace not indexed yet</h2>
            <p className="vibe-recovery-desc">
              The VibeTrace database has no indexed symbols. Run the indexer in your repository root
              to build the architecture graph.
            </p>
            <div className="vibe-recovery-code">
              <code>vibetrace index</code>
            </div>
            <div className="vibe-recovery-actions">
              <button type="button" onClick={onRetry} className="vibe-btn vibe-btn-primary">
                <RefreshCw size={14} aria-hidden="true" />
                <span>Check Again</span>
              </button>
              {onOpenDocs && (
                <button type="button" onClick={onOpenDocs} className="vibe-btn">
                  Check Docs
                </button>
              )}
            </div>
          </section>
        </div>
      )}

      {showCenteredFilterEmpty && (
        <div className="vibe-recovery-backdrop">
          <section
            className="vibe-recovery-card is-warning"
            role="status"
            data-testid="recovery-card-filter-empty"
          >
            <div className="vibe-recovery-icon is-warning" aria-hidden="true">
              <FilterX size={24} />
            </div>
            <h2 className="vibe-recovery-title">No symbols match active filters</h2>
            <p className="vibe-recovery-desc">
              All {totalNodesCount.toLocaleString()} indexed symbols are hidden by your current
              search query or filter settings.
            </p>
            <div className="vibe-recovery-actions">
              <button type="button" onClick={onResetFilters} className="vibe-btn vibe-btn-primary">
                <RotateCcw size={14} aria-hidden="true" />
                <span>Reset Filters</span>
              </button>
            </div>
          </section>
        </div>
      )}

      {showFloatingAlert && (
        <div
          className={
            isSidebarOpen ? "vibe-floating-alert-lane is-sidebar-open" : "vibe-floating-alert-lane"
          }
        >
          <div
            className="vibe-error-banner vibe-floating-alert"
            role="alert"
            data-testid="floating-error-alert"
          >
            <AlertTriangle size={15} aria-hidden="true" className="vibe-floating-alert-icon" />
            <span className="vibe-floating-alert-text" title={error ?? undefined}>
              <strong>Error:</strong> {error}
            </span>
            <div className="vibe-floating-alert-actions">
              <button type="button" onClick={onRetry} className="vibe-error-retry-btn">
                Retry
              </button>
              <button
                type="button"
                onClick={handleDismiss}
                className="vibe-error-dismiss-btn"
                aria-label="Dismiss alert"
              >
                <X size={13} aria-hidden="true" />
                <span>Dismiss</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
