import * as vscode from "vscode";
import { VibeTraceApiClient } from "./client/api_client.js";
import { VibeTraceWsClient } from "./client/ws_client.js";
import { VibeTraceCodeActionProvider } from "./providers/codeaction_provider.js";
import { VibeTraceCodeLensProvider } from "./providers/codelens_provider.js";
import { VibeTraceContextMenuProvider } from "./providers/context_menu.js";
import { VibeTraceDiagnosticsProvider } from "./providers/diagnostics_provider.js";
import { type DaemonConnectionState, VibeTraceDaemonManager } from "./server/daemon_manager.js";
import { openMapRoomTab, updateMapRoomTabState } from "./views/map_room_tab.js";
import { VibeTraceMapRoomWebviewProvider } from "./views/map_room_webview.js";
import { VibeTraceReviewTreeProvider } from "./views/review_tree_provider.js";
import { VibeTraceTraceTreeProvider } from "./views/trace_tree_provider.js";

let wsClient: VibeTraceWsClient | null = null;
let diagnosticsProvider: VibeTraceDiagnosticsProvider | null = null;
let statusBarItem: vscode.StatusBarItem | null = null;

const SUPPORTED_LANGUAGES = [
  "python",
  "typescript",
  "javascript",
  "typescriptreact",
  "javascriptreact",
  "go",
  "rust",
  "csharp",
];

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const config = vscode.workspace.getConfiguration("vibetrace");
  const configuredPort = config.get<number>("port", 8000);
  const daemonUrl = config.get<string>("daemonUrl", `http://127.0.0.1:${configuredPort}`);
  const wsUrl = config.get<string>("wsUrl", `ws://127.0.0.1:${configuredPort}/ws`);
  const autoStart = config.get<boolean>("autoStartDaemon", true);

  const apiClient = new VibeTraceApiClient(daemonUrl);
  wsClient = new VibeTraceWsClient(wsUrl);
  context.subscriptions.push(wsClient);

  // Managed Daemon Lifecycle
  const manager = new VibeTraceDaemonManager(apiClient);
  context.subscriptions.push(manager);

  // Native Tree View Providers
  const traceTreeProvider = new VibeTraceTraceTreeProvider();
  const reviewTreeProvider = new VibeTraceReviewTreeProvider(apiClient);

  context.subscriptions.push(
    vscode.window.registerTreeDataProvider("vibetrace.traceView", traceTreeProvider)
  );
  context.subscriptions.push(
    vscode.window.registerTreeDataProvider("vibetrace.reviewView", reviewTreeProvider)
  );

  // In-Editor & CodeLens Providers
  const codeLensProvider = new VibeTraceCodeLensProvider(apiClient);
  diagnosticsProvider = new VibeTraceDiagnosticsProvider(apiClient);
  context.subscriptions.push(diagnosticsProvider);
  const contextMenuProvider = new VibeTraceContextMenuProvider(
    apiClient,
    () => {
      codeLensProvider.refresh();
      reviewTreeProvider.refresh();
    },
    (trace) => {
      traceTreeProvider.setTrace(trace);
      vscode.commands.executeCommand("vibetrace.traceView.focus");
    }
  );

  const mapRoomProvider = new VibeTraceMapRoomWebviewProvider(apiClient, daemonUrl, () =>
    openMapRoomTab(context, apiClient.getBaseUrl(), undefined, manager.getState())
  );

  // Register CodeLens & CodeActions for each language selector
  const codeActionProvider = new VibeTraceCodeActionProvider();
  for (const lang of SUPPORTED_LANGUAGES) {
    context.subscriptions.push(
      vscode.languages.registerCodeLensProvider(
        { language: lang, scheme: "file" },
        codeLensProvider
      )
    );
    context.subscriptions.push(
      vscode.languages.registerCodeActionsProvider(
        { language: lang, scheme: "file" },
        codeActionProvider,
        {
          providedCodeActionKinds: VibeTraceCodeActionProvider.providedCodeActionKinds,
        }
      )
    );
  }

  // Register Sidebar Webview View
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider("vibetrace.mapRoomView", mapRoomProvider)
  );

  // Status Bar Item
  statusBarItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBarItem.command = "vibetrace.openMapRoomTab";
  statusBarItem.text = "$(pulse) VibeTrace: Starting...";
  statusBarItem.tooltip = "Click to open VibeTrace Architecture Map";
  statusBarItem.show();
  context.subscriptions.push(statusBarItem);

  let hasShownFailureToast = false;

  const syncStatusBar = (state: DaemonConnectionState): void => {
    if (!statusBarItem) {
      return;
    }
    switch (state.status) {
      case "starting":
        statusBarItem.text = "$(pulse) VibeTrace: Starting...";
        statusBarItem.tooltip =
          state.reason || `Starting VibeTrace Daemon on ${state.daemonUrl}...`;
        break;
      case "online":
        statusBarItem.text = "$(pass) VibeTrace: Online";
        statusBarItem.tooltip = `VibeTrace Daemon active on ${state.daemonUrl}`;
        break;
      case "auth_error":
        statusBarItem.text = "$(lock) VibeTrace: Auth Error";
        statusBarItem.tooltip =
          state.reason || `Authentication failed on ${state.daemonUrl}. Click to inspect.`;
        break;
      default:
        statusBarItem.text = "$(circle-slash) VibeTrace: Offline";
        statusBarItem.tooltip =
          state.reason || `VibeTrace Daemon unreachable on ${state.daemonUrl}. Click to inspect.`;
        break;
    }
  };

  const maybeNotifyFailure = (state: DaemonConnectionState): void => {
    if (state.status === "online") {
      hasShownFailureToast = false;
      return;
    }
    const isNotifiableFailure =
      state.status === "failed" || state.status === "auth_error" || state.source === "exit";
    if (!isNotifiableFailure || hasShownFailureToast) {
      return;
    }
    hasShownFailureToast = true;
    const message = `VibeTrace: ${state.reason || "Daemon is unavailable."}`;
    void vscode.window.showWarningMessage(message, "Retry Start", "Show Logs").then((selection) => {
      if (selection === "Retry Start") {
        void vscode.commands.executeCommand("vibetrace.restartDaemon");
      } else if (selection === "Show Logs") {
        void vscode.commands.executeCommand("vibetrace.showDaemonLogs");
      }
    });
  };

  // Subscribe all 4 extension surfaces to shared daemon state
  context.subscriptions.push(
    manager.onDidChangeState((state) => {
      syncStatusBar(state);
      mapRoomProvider.updateConnectionState(state);
      reviewTreeProvider.updateConnectionState(state);
      updateMapRoomTabState(state);
      maybeNotifyFailure(state);
    })
  );

  const syncEndpointsFromStartResult = (port: number, token?: string): void => {
    const newUrl = `http://127.0.0.1:${port}`;
    const newWs = `ws://127.0.0.1:${port}/ws`;
    if (token) {
      apiClient.updateApiToken(token);
      wsClient?.updateApiToken(token);
    }
    apiClient.updateBaseUrl(newUrl);
    mapRoomProvider.updateDaemonUrl(newUrl);
    wsClient?.updateUrl(newWs);
  };

  const runDaemonStartup = async (isManualRestart: boolean): Promise<void> => {
    const cfg = vscode.workspace.getConfiguration("vibetrace");
    const targetPort = cfg.get<number>("port", configuredPort);
    if (isManualRestart) {
      hasShownFailureToast = false;
    }
    try {
      const res = isManualRestart
        ? await manager.restartDaemon(targetPort)
        : await manager.ensureDaemonRunning(targetPort);
      if (res.success) {
        syncEndpointsFromStartResult(res.port, res.token);
        wsClient?.reconnect();
      }
    } catch (err) {
      manager.updateState({
        status: "failed",
        reason: `Failed to start VibeTrace daemon: ${
          err instanceof Error ? err.message : String(err)
        }`,
        port: targetPort,
        daemonUrl: apiClient.getBaseUrl(),
        source: isManualRestart ? "manual_restart" : "startup",
      });
    }
  };

  // Register Commands
  contextMenuProvider.registerCommands(context);

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.selectRoute", (routeIndex: number) => {
      traceTreeProvider.selectRoute(routeIndex);
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.openMapRoom", () => {
      openMapRoomTab(context, apiClient.getBaseUrl(), undefined, manager.getState());
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.openMapRoomTab", () => {
      openMapRoomTab(context, apiClient.getBaseUrl(), "VibeTrace: Map Room", manager.getState());
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.openQualityGateTab", () => {
      openMapRoomTab(
        context,
        apiClient.getBaseUrl(),
        "VibeTrace: Quality Gate",
        manager.getState()
      );
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.refreshReview", () => {
      reviewTreeProvider.refresh();
      diagnosticsProvider?.invalidateReviewCache();
      if (vscode.window.activeTextEditor?.document) {
        diagnosticsProvider?.checkDocument(vscode.window.activeTextEditor.document);
      }
      vscode.window.showInformationMessage("VibeTrace: Refreshed scan issues & quality gate.");
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.clearTrace", () => {
      traceTreeProvider.setTrace(null);
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.restartDaemon", async () => {
      await runDaemonStartup(true);
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("vibetrace.showDaemonLogs", () => {
      manager.showLogs();
    })
  );

  // Auto-refresh sidebar symbols on active editor change
  context.subscriptions.push(
    vscode.window.onDidChangeActiveTextEditor(() => {
      void mapRoomProvider.refresh();
    })
  );

  // WebSocket Live Events
  wsClient.onRefresh(() => {
    codeLensProvider.refresh();
    void mapRoomProvider.refresh();
    if (diagnosticsProvider) {
      diagnosticsProvider.checkStagedSafety();
    }
  });

  wsClient.onAgentFocus((payload) => {
    mapRoomProvider.postFocusEvent(payload.from_symbol || "", payload.node_ids);
  });

  wsClient.onConnectionChange((connected) => {
    const current = manager.getState().status;
    if (connected && current !== "online") {
      void manager.checkConnection("ws");
    } else if (!connected && current === "online") {
      void manager.checkConnection("ws");
    }
  });

  // Watch for configuration changes
  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration(async (e) => {
      if (
        e.affectsConfiguration("vibetrace.port") ||
        e.affectsConfiguration("vibetrace.daemonUrl")
      ) {
        const cfg = vscode.workspace.getConfiguration("vibetrace");
        const newPort = cfg.get<number>("port", 8000);
        const newDaemon = cfg.get<string>("daemonUrl", `http://127.0.0.1:${newPort}`);
        apiClient.updateBaseUrl(newDaemon);
        mapRoomProvider.updateDaemonUrl(newDaemon);
        if (e.affectsConfiguration("vibetrace.port") && wsClient) {
          const newWs = cfg.get<string>("wsUrl", `ws://127.0.0.1:${newPort}/ws`);
          wsClient.updateUrl(newWs);
        }
        await manager.checkConnection("health_check");
      }
      if (e.affectsConfiguration("vibetrace.wsUrl")) {
        const cfg = vscode.workspace.getConfiguration("vibetrace");
        const newPort = cfg.get<number>("port", 8000);
        const newWs = cfg.get<string>("wsUrl", `ws://127.0.0.1:${newPort}/ws`);
        if (wsClient) {
          wsClient.updateUrl(newWs);
        }
      }
    })
  );

  // Start daemon or check health in background without blocking VS Code activation
  if (autoStart) {
    if (vscode.workspace.isTrusted === true) {
      void runDaemonStartup(false).then(() => {
        wsClient?.connect();
      });
    } else if (typeof vscode.workspace.onDidGrantWorkspaceTrust === "function") {
      context.subscriptions.push(
        vscode.workspace.onDidGrantWorkspaceTrust(() => {
          void runDaemonStartup(false).then(() => {
            wsClient?.connect();
          });
        })
      );
    }
  } else {
    void manager.checkConnection("health_check").then(() => {
      wsClient?.connect();
    });
  }
}

export function deactivate(): void {
  // All disposables are registered in context.subscriptions and disposed by VS Code.
  wsClient = null;
  diagnosticsProvider = null;
  statusBarItem = null;
}
