import * as crypto from "node:crypto";
import * as vscode from "vscode";
import { type DaemonConnectionState, DEFAULT_DAEMON_PORT } from "../server/daemon_manager.js";

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);

let activePanel: vscode.WebviewPanel | null = null;
let activePanelUrl: string | null = null;
let activePanelRenderKey: string | null = null;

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

export function sanitizeDaemonUrl(daemonUrl: string): string {
  try {
    const parsed = new URL(daemonUrl);
    const isHttp = parsed.protocol === "http:" || parsed.protocol === "https:";
    const isLoopback = LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase());
    if (isHttp && isLoopback) {
      return parsed.toString();
    }
  } catch {
    // Fallback to default loopback daemon port
  }
  return `http://127.0.0.1:${DEFAULT_DAEMON_PORT}/`;
}

function getFrameOrigin(safeUrl: string): string {
  try {
    return new URL(safeUrl).origin;
  } catch {
    return `http://127.0.0.1:${DEFAULT_DAEMON_PORT}`;
  }
}

function buildMapRoomIframeHtml(safeUrl: string): string {
  const frameOrigin = getFrameOrigin(safeUrl);
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src ${frameOrigin}; style-src 'unsafe-inline';">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>VibeTrace Architecture Map</title>
  <style>
    body, html {
      margin: 0;
      padding: 0;
      width: 100%;
      height: 100%;
      overflow: hidden;
      background-color: var(--vscode-editor-background, #1e1e1e);
    }
    iframe {
      width: 100%;
      height: 100%;
      border: none;
    }
  </style>
</head>
<body>
  <iframe src="${encodeURI(safeUrl)}" allow="cross-origin-isolated; fullscreen"></iframe>
</body>
</html>`;
}

function buildMapRoomFallbackHtml(safeUrl: string, state: DaemonConnectionState): string {
  const nonce = generateNonce();
  const isStarting = state.status === "starting";
  const isAuthError = state.status === "auth_error";
  const title = isStarting
    ? "Starting VibeTrace Daemon..."
    : isAuthError
      ? "VibeTrace Authentication Error (HTTP 401)"
      : "VibeTrace Daemon Offline";
  const reason =
    state.reason ||
    (isAuthError
      ? "The daemon rejected the Bearer API token. Restart the managed daemon or check VIBETRACE_API_TOKEN."
      : `Could not reach VibeTrace daemon at ${safeUrl}.`);
  const primaryLabel = isAuthError ? "Restart Daemon" : "Start / Restart Daemon";

  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>VibeTrace Architecture Map</title>
  <style>
    body, html {
      margin: 0;
      padding: 0;
      width: 100%;
      height: 100%;
      background-color: var(--vscode-editor-background, #1e1e1e);
      color: var(--vscode-foreground, #cccccc);
      font-family: var(--vscode-font-family, sans-serif);
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .panel {
      max-width: 460px;
      width: calc(100% - 48px);
      padding: 24px;
      border-radius: 6px;
      background: var(--vscode-sideBar-background, #252526);
      border: 1px solid var(--vscode-panel-border, #3c3c3c);
      box-sizing: border-box;
    }
    .badge {
      display: inline-block;
      font-size: 11px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
      margin-bottom: 10px;
      background: ${isStarting ? "rgba(204, 167, 0, 0.2)" : "rgba(241, 76, 76, 0.2)"};
      color: ${isStarting ? "#cca700" : "#f48771"};
    }
    h1 {
      margin: 0 0 8px 0;
      font-size: 16px;
      font-weight: 600;
    }
    p {
      margin: 0 0 12px 0;
      font-size: 13px;
      line-height: 1.5;
      opacity: 0.9;
      word-break: break-word;
    }
    .meta {
      font-size: 11px;
      opacity: 0.7;
      margin-bottom: 16px;
    }
    .actions {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }
    button {
      border: none;
      border-radius: 3px;
      padding: 7px 14px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    button:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }
    .btn-primary {
      background: var(--vscode-button-background, #0e70c0);
      color: var(--vscode-button-foreground, #ffffff);
    }
    .btn-primary:hover:not(:disabled) {
      background: var(--vscode-button-hoverBackground, #1177bb);
    }
    .btn-secondary {
      background: var(--vscode-button-secondaryBackground, #3a3d41);
      color: var(--vscode-button-secondaryForeground, #ffffff);
    }
    .btn-secondary:hover:not(:disabled) {
      background: var(--vscode-button-secondaryHoverBackground, #45494e);
    }
  </style>
</head>
<body>
  <div class="panel" role="status">
    <span class="badge">${escapeHtml(state.status.toUpperCase())}</span>
    <h1>${escapeHtml(title)}</h1>
    <p>${escapeHtml(reason)}</p>
    <div class="meta">Target daemon: <code>${escapeHtml(safeUrl)}</code> &mdash; This tab will automatically load the Architecture Map when the daemon returns online.</div>
    <div class="actions">
      <button type="button" class="btn-primary" data-cmd="restartDaemon"${isStarting ? " disabled" : ""}>${primaryLabel}</button>
      <button type="button" class="btn-secondary" data-cmd="showLogs">Show Daemon Logs</button>
    </div>
  </div>
  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    document.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target.closest("[data-cmd]") : null;
      if (!target) return;
      if (target instanceof HTMLButtonElement && target.disabled) return;
      const cmd = target.getAttribute("data-cmd");
      if (cmd) {
        vscode.postMessage({ command: cmd });
      }
    });
  </script>
</body>
</html>`;
}

function buildMapRoomTabHtml(safeUrl: string, state: DaemonConnectionState): string {
  if (state.status === "online") {
    return buildMapRoomIframeHtml(safeUrl);
  }
  return buildMapRoomFallbackHtml(safeUrl, state);
}

function makeRenderKey(safeUrl: string, state: DaemonConnectionState): string {
  return `${safeUrl}|${state.status}|${state.reason ?? ""}`;
}

export function updateMapRoomTabState(state: DaemonConnectionState): void {
  if (!activePanel) {
    return;
  }
  const safeUrl = sanitizeDaemonUrl(state.daemonUrl || activePanelUrl || "");
  const renderKey = makeRenderKey(safeUrl, state);
  if (activePanelRenderKey !== renderKey) {
    activePanelUrl = safeUrl;
    activePanelRenderKey = renderKey;
    activePanel.webview.html = buildMapRoomTabHtml(safeUrl, state);
  }
}

export function openMapRoomTab(
  context: vscode.ExtensionContext,
  daemonUrl: string,
  title = "VibeTrace: Map Room & Quality Gate",
  connectionState?: DaemonConnectionState
): vscode.WebviewPanel {
  const safeUrl = sanitizeDaemonUrl(daemonUrl);
  const effectiveState: DaemonConnectionState = connectionState ?? {
    status: "online",
    daemonUrl: safeUrl,
    port: DEFAULT_DAEMON_PORT,
    updatedAt: Date.now(),
  };
  const renderKey = makeRenderKey(safeUrl, effectiveState);

  if (activePanel) {
    activePanel.title = title;
    if (activePanelRenderKey !== renderKey) {
      activePanelUrl = safeUrl;
      activePanelRenderKey = renderKey;
      activePanel.webview.html = buildMapRoomTabHtml(safeUrl, effectiveState);
    }
    activePanel.reveal(vscode.ViewColumn.One);
    return activePanel;
  }

  const panel = vscode.window.createWebviewPanel(
    "vibetrace.mapRoomTab",
    title,
    vscode.ViewColumn.One,
    {
      enableScripts: true,
      retainContextWhenHidden: true,
    }
  );
  activePanel = panel;
  panel.iconPath = vscode.Uri.joinPath(context.extensionUri, "resources", "icon.svg");
  activePanelUrl = safeUrl;
  activePanelRenderKey = renderKey;
  panel.webview.html = buildMapRoomTabHtml(safeUrl, effectiveState);

  const messageDisposable = panel.webview.onDidReceiveMessage(async (message) => {
    switch (message?.command) {
      case "restartDaemon":
      case "retry": {
        await vscode.commands.executeCommand("vibetrace.restartDaemon");
        break;
      }
      case "showLogs": {
        await vscode.commands.executeCommand("vibetrace.showDaemonLogs");
        break;
      }
    }
  });

  panel.onDidDispose(() => {
    messageDisposable.dispose();
    if (activePanel === panel) {
      activePanel = null;
      activePanelUrl = null;
      activePanelRenderKey = null;
    }
  });

  return panel;
}
