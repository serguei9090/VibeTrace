import { AlertTriangle, RefreshCw, RotateCcw } from "lucide-react";
import React from "react";

export interface ErrorBoundaryProps {
  children: React.ReactNode;
  scope?: "app" | "map-room";
  onReset?: () => void;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo): void {
    console.error(`[VibeTrace ErrorBoundary:${this.props.scope ?? "app"}]`, error, errorInfo);
  }

  private handleReset = (): void => {
    this.setState({ error: null });
    this.props.onReset?.();
  };

  private handleReloadApp = (): void => {
    if (typeof window !== "undefined") {
      window.location.reload();
    }
  };

  render(): React.ReactNode {
    const { error } = this.state;
    const { children, scope = "app" } = this.props;

    if (!error) {
      return children;
    }

    const isMapRoom = scope === "map-room";
    const heading = isMapRoom
      ? "Map Room encountered a render error"
      : "VibeTrace encountered a render error";
    const description = isMapRoom
      ? "An unexpected error occurred while rendering the architecture graph. Reload the Map Room view or reload the application."
      : "An unexpected runtime error prevented the workspace from rendering. Try resetting the view or reloading the application.";
    const resetLabel = isMapRoom ? "Reload Map Room" : "Try Again";

    return (
      <div
        className={
          isMapRoom ? "vibe-error-boundary-shell is-map-room" : "vibe-error-boundary-shell"
        }
        data-error-boundary={scope}
      >
        <section className="vibe-recovery-card is-error" role="alert">
          <div className="vibe-recovery-icon is-error" aria-hidden="true">
            <AlertTriangle size={24} />
          </div>
          <h2 className="vibe-recovery-title">{heading}</h2>
          <p className="vibe-recovery-desc">{description}</p>
          <div className="vibe-recovery-code">
            <code>{error.message || "Unexpected rendering failure"}</code>
          </div>
          <div className="vibe-recovery-actions">
            <button type="button" onClick={this.handleReset} className="vibe-btn vibe-btn-primary">
              <RotateCcw size={14} aria-hidden="true" />
              <span>{resetLabel}</span>
            </button>
            <button type="button" onClick={this.handleReloadApp} className="vibe-btn">
              <RefreshCw size={14} aria-hidden="true" />
              <span>Reload App</span>
            </button>
          </div>
        </section>
      </div>
    );
  }
}
