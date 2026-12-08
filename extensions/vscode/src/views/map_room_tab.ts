import * as vscode from "vscode";

let activePanel: vscode.WebviewPanel | null = null;
let activePanelUrl: string | null = null;

function sanitizeDaemonUrl(daemonUrl: string): string {
  try {
    const parsed = new URL(daemonUrl);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    // Fallback to default
  }
  return "http://localhost:4000";
}

function buildMapRoomTabHtml(safeUrl: string): string {
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src ${safeUrl}; style-src 'unsafe-inline';">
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

export function openMapRoomTab(
  context: vscode.ExtensionContext,
  daemonUrl: string,
  title = "VibeTrace: Map Room & Quality Gate"
): vscode.WebviewPanel {
  const safeUrl = sanitizeDaemonUrl(daemonUrl);

  if (activePanel) {
    activePanel.title = title;
    if (activePanelUrl !== safeUrl) {
      activePanelUrl = safeUrl;
      activePanel.webview.html = buildMapRoomTabHtml(safeUrl);
    }
    activePanel.reveal(vscode.ViewColumn.One);
    return activePanel;
  }

  activePanel = vscode.window.createWebviewPanel(
    "vibetrace.mapRoomTab",
    title,
    vscode.ViewColumn.One,
    {
      enableScripts: false,
      retainContextWhenHidden: true,
    }
  );

  activePanel.iconPath = vscode.Uri.joinPath(context.extensionUri, "resources", "icon.svg");
  activePanelUrl = safeUrl;
  activePanel.webview.html = buildMapRoomTabHtml(safeUrl);

  activePanel.onDidDispose(() => {
    activePanel = null;
    activePanelUrl = null;
  });

  return activePanel;
}
