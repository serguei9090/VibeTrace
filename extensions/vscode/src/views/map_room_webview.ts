import * as crypto from "node:crypto";
import * as vscode from "vscode";
import type { ProjectStatus, VibeTraceApiClient } from "../client/api_client.js";
import type { DaemonConnectionState, DaemonConnectionStatus } from "../server/daemon_manager.js";

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function generateNonce(): string {
  return crypto.randomBytes(16).toString("hex");
}

interface ActiveFileSymbol {
  name: string;
  line: number;
  totalCallers: number;
  riskLevel: "LOW" | "MEDIUM" | "HIGH";
}

export class VibeTraceMapRoomWebviewProvider implements vscode.WebviewViewProvider {
  private view?: vscode.WebviewView;
  private apiClient: VibeTraceApiClient;
  private daemonUrl: string;
  private onOpenTabRequested: () => void;
  private connectionState: DaemonConnectionState;

  constructor(
    apiClient: VibeTraceApiClient,
    daemonUrl = "http://127.0.0.1:8000",
    onOpenTabRequested: () => void = () => {}
  ) {
    this.apiClient = apiClient;
    this.daemonUrl = daemonUrl;
    this.onOpenTabRequested = onOpenTabRequested;
    this.connectionState = {
      status: "offline",
      daemonUrl,
      port: 8000,
      updatedAt: Date.now(),
    };
  }

  public updateDaemonUrl(daemonUrl: string): void {
    this.daemonUrl = daemonUrl;
    this.connectionState = {
      ...this.connectionState,
      daemonUrl,
      updatedAt: Date.now(),
    };
    if (this.view) {
      void this.refresh();
    }
  }

  public updateConnectionState(state: DaemonConnectionState): void {
    this.connectionState = { ...state };
    if (state.daemonUrl) {
      this.daemonUrl = state.daemonUrl;
    }
    if (this.view) {
      void this.refresh();
    }
  }

  public resolveWebviewView(
    webviewView: vscode.WebviewView,
    _context: vscode.WebviewViewResolveContext,
    _token: vscode.CancellationToken
  ): void {
    this.view = webviewView;
    webviewView.webview.options = {
      enableScripts: true,
      enableForms: true,
    };

    const messageDisposable = webviewView.webview.onDidReceiveMessage(async (message) => {
      switch (message.command) {
        case "openMapRoomTab": {
          this.onOpenTabRequested();
          break;
        }
        case "openMapRoomExternal": {
          await vscode.env.openExternal(vscode.Uri.parse(this.daemonUrl));
          break;
        }
        case "reindex": {
          await vscode.commands.executeCommand("vibetrace.reindex");
          break;
        }
        case "restartDaemon": {
          await vscode.commands.executeCommand("vibetrace.restartDaemon");
          break;
        }
        case "showLogs": {
          await vscode.commands.executeCommand("vibetrace.showDaemonLogs");
          break;
        }
        case "inspectCallers": {
          await vscode.commands.executeCommand("vibetrace.inspectCallers", message.symbol);
          break;
        }
        case "copySlice": {
          await vscode.commands.executeCommand("vibetrace.copySlice");
          break;
        }
        case "jumpToLine": {
          if (message.line !== undefined) {
            this.jumpToActiveEditorLine(message.line);
          }
          break;
        }
        case "refresh": {
          await this.refresh();
          break;
        }
      }
    });

    webviewView.onDidDispose(() => {
      messageDisposable.dispose();
      if (this.view === webviewView) {
        this.view = undefined;
      }
    });

    void this.refresh();
  }

  public async refresh(): Promise<void> {
    if (!this.view) return;

    let effectiveState: DaemonConnectionState = { ...this.connectionState };
    let projectStatus: ProjectStatus | null = null;
    let topologyStats = { nodes: 0, edges: 0 };

    if (effectiveState.status !== "starting") {
      const graphResult = await this.apiClient.getHealthResult();
      if (graphResult.ok) {
        topologyStats = graphResult.data;
        effectiveState = {
          ...effectiveState,
          status: "online",
          reason: undefined,
          daemonUrl: this.apiClient.getBaseUrl(),
          updatedAt: Date.now(),
        };
        projectStatus = await this.apiClient.getProjectStatus();
      } else if (graphResult.status === "auth_error") {
        effectiveState = {
          ...effectiveState,
          status: "auth_error",
          reason: graphResult.message,
          httpStatus: graphResult.httpStatus ?? 401,
          daemonUrl: this.apiClient.getBaseUrl(),
          updatedAt: Date.now(),
        };
      } else if (graphResult.status === "server_error") {
        effectiveState = {
          ...effectiveState,
          status: "failed",
          reason: graphResult.message,
          httpStatus: graphResult.httpStatus,
          daemonUrl: this.apiClient.getBaseUrl(),
          updatedAt: Date.now(),
        };
      } else {
        const preservedReason =
          (this.connectionState.status === "failed" || this.connectionState.status === "offline") &&
          this.connectionState.reason
            ? this.connectionState.reason
            : graphResult.message;
        effectiveState = {
          ...effectiveState,
          status: this.connectionState.status === "failed" ? "failed" : "offline",
          reason: preservedReason,
          daemonUrl: this.apiClient.getBaseUrl(),
          updatedAt: Date.now(),
        };
      }
    }

    const isConnected = effectiveState.status === "online";
    const activeSymbols = await this.extractActiveFileSymbols(isConnected);
    this.view.webview.html = this.renderHtml(
      effectiveState,
      projectStatus,
      topologyStats,
      activeSymbols
    );
  }

  public postFocusEvent(symbol: string, nodeIds: string[]): void {
    if (this.view) {
      this.view.webview.postMessage({
        type: "agent_focus",
        symbol,
        nodeIds,
      });
    }
  }

  private async extractActiveFileSymbols(isConnected: boolean): Promise<{
    fileName: string;
    filePath: string;
    symbols: ActiveFileSymbol[];
  } | null> {
    const editor = vscode.window.activeTextEditor;
    if (!editor || editor.document.uri.scheme !== "file") {
      return null;
    }

    const doc = editor.document;
    const text = doc.getText();
    const lines = text.split(/\r?\n/);
    const lang = doc.languageId;
    const pat =
      lang === "python"
        ? /^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)/
        : /^\s*(?:export\s+)?(?:async\s+)?(?:function|class|const|func|fn)\s+([A-Za-z_][A-Za-z0-9_]*)/;

    const rawSymbols: Array<{ name: string; line: number }> = [];
    for (let i = 0; i < Math.min(lines.length, 400); i++) {
      const m = pat.exec(lines[i]);
      if (m?.[1]) {
        rawSymbols.push({ name: m[1], line: i });
      }
    }

    const results: ActiveFileSymbol[] = [];
    for (const sym of rawSymbols.slice(0, 12)) {
      const guard = isConnected
        ? await this.apiClient.getCallerGuard(sym.name, doc.uri.fsPath)
        : null;
      results.push({
        name: sym.name,
        line: sym.line,
        totalCallers: guard?.total_callers ?? 0,
        riskLevel: guard?.risk_level ?? "LOW",
      });
    }

    return {
      fileName: vscode.workspace.asRelativePath(doc.uri),
      filePath: doc.uri.fsPath,
      symbols: results,
    };
  }

  private jumpToActiveEditorLine(line: number): void {
    const editor = vscode.window.activeTextEditor;
    if (!editor) return;
    const pos = new vscode.Position(Math.max(0, line), 0);
    editor.selection = new vscode.Selection(pos, pos);
    editor.revealRange(new vscode.Range(pos, pos), vscode.TextEditorRevealType.InCenter);
  }

  private getStatusMeta(status: DaemonConnectionStatus): { color: string; label: string } {
    switch (status) {
      case "online":
        return { color: "#4ec9b0", label: "Online" };
      case "starting":
        return { color: "#cca700", label: "Starting..." };
      case "auth_error":
        return { color: "#f48771", label: "Auth Error" };
      case "failed":
        return { color: "#f14c4c", label: "Failed" };
      default:
        return { color: "#f14c4c", label: "Offline" };
    }
  }

  private renderHtml(
    connectionState: DaemonConnectionState,
    project: (ProjectStatus & { is_federated?: boolean }) | null,
    stats: { nodes: number; edges: number },
    activeFile: { fileName: string; filePath: string; symbols: ActiveFileSymbol[] } | null
  ): string {
    const isConnected = connectionState.status === "online";
    const { color: statusColor, label: statusText } = this.getStatusMeta(connectionState.status);
    const isFederated = project?.is_federated === true;
    const disabledAttr = isConnected ? "" : " disabled";

    let recoveryBannerHtml = "";
    if (!isConnected) {
      const isStarting = connectionState.status === "starting";
      const isAuthError = connectionState.status === "auth_error";
      const bannerTitle = isStarting
        ? "Starting VibeTrace Daemon..."
        : isAuthError
          ? "Authentication Rejected (HTTP 401)"
          : "VibeTrace Daemon Unavailable";
      const reasonText =
        connectionState.reason ||
        (isAuthError
          ? "API token rejected. Restart the managed daemon or check VIBETRACE_API_TOKEN."
          : `Daemon is unreachable at ${this.daemonUrl}.`);
      const primaryActionLabel = isAuthError ? "Restart Daemon" : "Start Daemon";

      recoveryBannerHtml = `
  <div class="status-banner ${isAuthError ? "status-banner-auth" : isStarting ? "status-banner-starting" : "status-banner-error"}" role="status">
    <div class="status-banner-title">${escapeHtml(bannerTitle)}</div>
    <div class="status-banner-reason">${escapeHtml(reasonText)}</div>
    <div class="recovery-actions">
      <button type="button" class="recovery-btn-primary" data-cmd="restartDaemon"${isStarting ? " disabled" : ""}>${primaryActionLabel}</button>
      <button type="button" data-cmd="refresh"${isStarting ? " disabled" : ""}>Retry</button>
      <button type="button" data-cmd="showLogs">Show Logs</button>
    </div>
  </div>`;
    }

    let symbolRows = "";
    if (activeFile && activeFile.symbols.length > 0) {
      symbolRows = activeFile.symbols
        .map((s) => {
          const badgeClass =
            s.totalCallers === 0
              ? "badge-leaf"
              : s.riskLevel === "HIGH"
                ? "badge-high"
                : "badge-med";
          const label = s.totalCallers === 0 ? "0 Callers (Leaf)" : `▲ ${s.totalCallers} Callers`;
          const safeName = escapeHtml(s.name);
          return `
          <div class="symbol-row" data-symbol-name="${safeName}">
            <div class="symbol-name" data-cmd="jumpToLine" data-line="${s.line}" title="Jump to line ${s.line + 1}">
              <code>${safeName}</code>
            </div>
            <div class="symbol-actions">
              <span class="badge ${badgeClass}">${label}</span>
              <button class="btn-icon" type="button" data-cmd="inspectCallers" data-symbol="${safeName}" title="Inspect Callers"${disabledAttr}>🔍</button>
            </div>
          </div>`;
        })
        .join("");
    } else {
      symbolRows = `<div class="empty-state">${
        activeFile
          ? "No top-level functions found in this file."
          : "Open any source file in editor to inspect functions & blast radius."
      }</div>`;
    }

    let workspaceHtml = "";
    if (isFederated && project) {
      const pills = project.members
        .map((m) => `<span class="pill">📁 ${escapeHtml(m.name)}</span>`)
        .join(" ");
      workspaceHtml = `
        <div class="card">
          <div class="card-title">🌐 Federated Workspace: <strong>${escapeHtml(project.project_name)}</strong></div>
          <div class="pill-group">${pills}</div>
        </div>`;
    } else {
      workspaceHtml = `
        <div class="card">
          <div class="card-title">📦 Workspace Code Graph</div>
          <div class="stats-grid">
            <div class="stat-box"><span class="stat-num">${stats.nodes}</span><span class="stat-label">Symbols</span></div>
            <div class="stat-box"><span class="stat-num">${stats.edges}</span><span class="stat-label">Relations</span></div>
          </div>
        </div>`;
    }

    const nonce = generateNonce();
    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>VibeTrace Control Panel</title>
  <style>
    body {
      font-family: var(--vscode-font-family);
      font-size: 11px;
      color: var(--vscode-foreground);
      background-color: var(--vscode-sideBar-background);
      padding: 10px;
      margin: 0;
      line-height: 1.4;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 10px;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--vscode-panel-border, #333);
    }
    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-weight: 600;
    }
    .status-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background-color: ${statusColor};
      box-shadow: 0 0 4px ${statusColor};
    }
    .status-banner {
      border-radius: 4px;
      padding: 8px;
      margin-bottom: 10px;
      border: 1px solid var(--vscode-panel-border, #444);
      background: var(--vscode-editor-background, #1e1e1e);
    }
    .status-banner-error {
      border-color: rgba(241, 76, 76, 0.55);
      background: rgba(241, 76, 76, 0.1);
    }
    .status-banner-auth {
      border-color: rgba(244, 135, 113, 0.65);
      background: rgba(244, 135, 113, 0.12);
    }
    .status-banner-starting {
      border-color: rgba(204, 167, 0, 0.55);
      background: rgba(204, 167, 0, 0.1);
    }
    .status-banner-title {
      font-weight: 600;
      margin-bottom: 4px;
      font-size: 11px;
    }
    .status-banner-reason {
      font-size: 10px;
      opacity: 0.9;
      margin-bottom: 8px;
      word-break: break-word;
    }
    .recovery-actions {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .recovery-actions button {
      flex: 1;
      min-width: 68px;
      background: var(--vscode-button-secondaryBackground, #3a3d41);
      color: var(--vscode-button-secondaryForeground, #ffffff);
      border: none;
      padding: 5px 6px;
      border-radius: 2px;
      cursor: pointer;
      font-size: 10px;
      font-weight: 600;
    }
    .recovery-actions button:hover:not(:disabled) {
      background: var(--vscode-button-secondaryHoverBackground, #45494e);
    }
    .recovery-actions .recovery-btn-primary {
      background: var(--vscode-button-background, #0e70c0);
      color: var(--vscode-button-foreground, #ffffff);
    }
    .recovery-actions .recovery-btn-primary:hover:not(:disabled) {
      background: var(--vscode-button-hoverBackground, #1177bb);
    }
    .primary-btn {
      width: 100%;
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
      border: none;
      padding: 7px 10px;
      border-radius: 3px;
      cursor: pointer;
      font-weight: 600;
      font-size: 11px;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      margin-bottom: 8px;
    }
    .primary-btn:hover:not(:disabled) {
      background-color: var(--vscode-button-hoverBackground);
    }
    .btn-row {
      display: flex;
      gap: 6px;
      margin-bottom: 12px;
    }
    .btn-row button {
      flex: 1;
      background: var(--vscode-button-secondaryBackground, #3a3d41);
      color: var(--vscode-button-secondaryForeground, #ffffff);
      border: none;
      padding: 5px;
      border-radius: 2px;
      cursor: pointer;
      font-size: 10px;
    }
    .btn-row button:hover:not(:disabled) {
      background: var(--vscode-button-secondaryHoverBackground, #45494e);
    }
    button:disabled {
      opacity: 0.45;
      cursor: not-allowed;
    }
    .card {
      background: var(--vscode-editor-background);
      border: 1px solid var(--vscode-panel-border, #2d2d2d);
      border-radius: 4px;
      padding: 8px;
      margin-bottom: 12px;
    }
    .card-title {
      font-weight: 600;
      margin-bottom: 6px;
      font-size: 11px;
    }
    .stats-grid {
      display: flex;
      gap: 8px;
    }
    .stat-box {
      flex: 1;
      background: var(--vscode-sideBar-background);
      border: 1px solid var(--vscode-panel-border, #333);
      border-radius: 3px;
      padding: 6px;
      text-align: center;
    }
    .stat-num {
      display: block;
      font-size: 14px;
      font-weight: 700;
      color: var(--vscode-button-background, #0e70c0);
    }
    .stat-label {
      font-size: 9px;
      opacity: 0.75;
    }
    .section-header {
      font-weight: 600;
      font-size: 11px;
      margin-bottom: 6px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .file-tag {
      font-size: 10px;
      color: var(--vscode-textLink-foreground);
      max-width: 140px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .symbol-list {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .symbol-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 4px 6px;
      background: var(--vscode-editor-background);
      border: 1px solid var(--vscode-panel-border, #2d2d2d);
      border-radius: 3px;
    }
    .symbol-name {
      cursor: pointer;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      flex: 1;
    }
    .symbol-name:hover {
      color: var(--vscode-textLink-activeForeground);
    }
    .symbol-actions {
      display: flex;
      align-items: center;
      gap: 4px;
    }
    .badge {
      font-size: 9px;
      padding: 1px 5px;
      border-radius: 3px;
      font-weight: 600;
    }
    .badge-leaf { background: #234d38; color: #4ec9b0; }
    .badge-med { background: #4d4423; color: #dcdcaa; }
    .badge-high { background: #5a2424; color: #f48771; }
    .btn-icon {
      background: transparent;
      border: none;
      cursor: pointer;
      padding: 2px;
      font-size: 10px;
    }
    .empty-state {
      padding: 12px;
      text-align: center;
      opacity: 0.65;
      font-style: italic;
      border: 1px dashed var(--vscode-panel-border, #333);
      border-radius: 3px;
    }
    .pill-group {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      margin-top: 4px;
    }
    .pill {
      background: var(--vscode-badge-background, #333);
      color: var(--vscode-badge-foreground, #fff);
      padding: 2px 6px;
      border-radius: 3px;
      font-size: 9px;
    }
  </style>
</head>
<body>
  <div class="header">
    <div class="status-badge">
      <div class="status-dot"></div>
      <span>${statusText}</span>
    </div>
    <span style="opacity: 0.7;">${escapeHtml(this.daemonUrl.replace(/^https?:\/\//, ""))}</span>
  </div>
  ${recoveryBannerHtml}

  <button class="primary-btn" type="button" data-cmd="openMapRoomTab"${disabledAttr}>
    🗺️ Open Architecture Map (Full Tab)
  </button>

  <div class="btn-row">
    <button type="button" data-cmd="reindex"${disabledAttr}>🔄 Reindex AST...</button>
    <button type="button" data-cmd="openMapRoomExternal"${disabledAttr}>🌐 In Browser</button>
  </div>

  <div class="section-header">
    <span>Active File Symbols</span>
    <span class="file-tag">${activeFile ? escapeHtml(activeFile.fileName) : ""}</span>
  </div>
  <div class="symbol-list">
    ${symbolRows}
  </div>

  <div style="margin-top: 12px;"></div>
  ${workspaceHtml}

  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    function send(cmd, data = {}) {
      vscode.postMessage({ command: cmd, ...data });
    }
    document.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target.closest("[data-cmd]") : null;
      if (!target) return;
      if (target instanceof HTMLButtonElement && target.disabled) return;
      const cmd = target.getAttribute("data-cmd");
      if (!cmd) return;
      const data = {};
      const lineAttr = target.getAttribute("data-line");
      if (lineAttr !== null) {
        data.line = Number(lineAttr);
      }
      const symbolAttr = target.getAttribute("data-symbol");
      if (symbolAttr !== null) {
        data.symbol = symbolAttr;
      }
      send(cmd, data);
    });
    window.addEventListener("message", (event) => {
      const msg = event.data;
      if (!msg || msg.type !== "agent_focus" || !msg.symbol) return;
      document.querySelectorAll(".symbol-row").forEach((row) => {
        const isMatch = row.getAttribute("data-symbol-name") === msg.symbol;
        row.style.outline = isMatch ? "1px solid var(--vscode-focusBorder, #007fd4)" : "";
      });
    });
  </script>
</body>
</html>`;
  }
}
