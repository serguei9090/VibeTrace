import { afterEach, beforeEach, describe, expect, it } from "bun:test";
import { EventEmitter as NodeEventEmitter } from "node:events";
import * as vscode from "vscode";
import { VibeTraceApiClient } from "../../client/api_client.js";
import {
  type DaemonConnectionState,
  DEFAULT_DAEMON_PORT,
  VibeTraceDaemonManager,
} from "../../server/daemon_manager.js";
import {
  openMapRoomTab,
  sanitizeDaemonUrl,
  updateMapRoomTabState,
} from "../../views/map_room_tab.js";
import { VibeTraceMapRoomWebviewProvider } from "../../views/map_room_webview.js";
import { VibeTraceReviewTreeProvider } from "../../views/review_tree_provider.js";
import { vscodeTestState } from "./vscode_shim.js";

function mockFetch(fn: (...args: any[]) => Promise<Response>): void {
  globalThis.fetch = fn as unknown as typeof fetch;
}

class FakeChildProcess extends NodeEventEmitter {
  public stdout = new NodeEventEmitter();
  public stderr = new NodeEventEmitter();
  public killed = false;
  public pid = 42424;

  public kill(): boolean {
    this.killed = true;
    return true;
  }
}

describe("VibeTraceApiClient typed health, graph stats, and review results", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("classifies HTTP 200, HTTP 401, HTTP 500, and network errors in checkHealth()", async () => {
    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "secret-token");

    mockFetch(async () => new Response(JSON.stringify({ nodes: [], edges: [] }), { status: 200 }));
    expect(await client.checkHealth()).toEqual({ status: "online", httpStatus: 200 });

    mockFetch(
      async () =>
        new Response(JSON.stringify({ detail: "Unauthorized" }), {
          status: 401,
          statusText: "Unauthorized",
        })
    );
    const authRes = await client.checkHealth();
    expect(authRes.status).toBe("auth_error");
    expect(authRes.httpStatus).toBe(401);
    expect(authRes.message).toContain("401");

    mockFetch(
      async () =>
        new Response("Internal Server Error", {
          status: 500,
          statusText: "Internal Server Error",
        })
    );
    const serverRes = await client.checkHealth();
    expect(serverRes.status).toBe("server_error");
    expect(serverRes.httpStatus).toBe(500);

    mockFetch(async () => {
      throw new Error("ECONNREFUSED");
    });
    const offlineRes = await client.checkHealth();
    expect(offlineRes.status).toBe("offline");
  });

  it("fetches graph stats with Authorization Bearer header", async () => {
    let capturedHeaders: Record<string, string> | undefined;
    mockFetch(async (_url: any, init?: RequestInit) => {
      capturedHeaders = init?.headers as Record<string, string> | undefined;
      return new Response(
        JSON.stringify({
          nodes: [{ id: "n1" }, { id: "n2" }, { id: "n3" }],
          edges: [{ source: "n1", target: "n2" }],
        }),
        { status: 200 }
      );
    });

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "graph-token");
    const res = await client.getGraphStats();
    expect(capturedHeaders?.Authorization).toBe("Bearer graph-token");
    expect(res).toEqual({
      ok: true,
      status: "online",
      data: { nodes: 3, edges: 1 },
    });
  });

  it("returns typed auth_error and offline errors from getReviewResult()", async () => {
    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "bad-token");

    mockFetch(
      async () => new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 })
    );
    const authRes = await client.getReviewResult("changed");
    expect(authRes.ok).toBe(false);
    if (!authRes.ok) {
      expect(authRes.status).toBe("auth_error");
      expect(authRes.httpStatus).toBe(401);
    }

    mockFetch(async () => {
      throw new Error("Connection refused");
    });
    const offlineRes = await client.getReviewResult("changed");
    expect(offlineRes.ok).toBe(false);
    if (!offlineRes.ok) {
      expect(offlineRes.status).toBe("offline");
    }
  });
});

describe("VibeTraceDaemonManager centralized state transitions", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vscodeTestState.reset();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("emits failed state when vibetrace and uv executables are missing and reveals logs on showLogs()", async () => {
    mockFetch(async () => {
      throw new Error("ECONNREFUSED");
    });

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "");
    const manager = new VibeTraceDaemonManager(client, {
      isPortAvailable: async () => true,
      resolveExecutable: () => null,
    });

    const transitions: DaemonConnectionState[] = [];
    manager.onDidChangeState((s) => transitions.push(s));

    const result = await manager.ensureDaemonRunning(8000);
    expect(result.success).toBe(false);
    expect(transitions.map((t) => t.status)).toEqual(["starting", "failed"]);
    expect(result.state.reason).toContain("Could not locate 'vibetrace' or 'uv'");

    manager.showLogs();
    expect(vscodeTestState.outputChannels[0]?.name).toBe("VibeTrace Daemon");
    expect(vscodeTestState.outputChannels[0]?.shown).toBe(true);
    manager.dispose();
  });

  it("emits auth_error when existing daemon rejects Bearer token with HTTP 401", async () => {
    mockFetch(
      async () => new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 })
    );

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "wrong-token");
    const manager = new VibeTraceDaemonManager(client);

    const transitions: DaemonConnectionState[] = [];
    manager.onDidChangeState((s) => transitions.push(s));

    const result = await manager.ensureDaemonRunning(8000);
    expect(result.success).toBe(false);
    expect(transitions.map((t) => t.status)).toEqual(["starting", "auth_error"]);
    expect(result.state.reason).toContain("401");
    manager.dispose();
  });

  it("emits failed state on startup timeout and terminates hung process", async () => {
    mockFetch(async () => {
      throw new Error("ECONNREFUSED");
    });

    const fakeChild = new FakeChildProcess();
    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "");
    const manager = new VibeTraceDaemonManager(client, {
      isPortAvailable: async () => true,
      resolveExecutable: () => ({ command: "vibetrace", args: ["serve", "--port", "8000"] }),
      spawn: (() => fakeChild as any) as any,
      readyTimeoutMs: 40,
      pollIntervalMs: 10,
    });

    const transitions: DaemonConnectionState[] = [];
    manager.onDidChangeState((s) => transitions.push(s));

    const result = await manager.ensureDaemonRunning(8000);
    expect(result.success).toBe(false);
    expect(transitions.map((t) => t.status)).toEqual(["starting", "failed"]);
    expect(result.state.reason).toContain("Timed out");
    expect(fakeChild.killed).toBe(true);
    manager.dispose();
  });

  it("emits online on startup and failed(exit) on unexpected mid-session crash", async () => {
    let serverReady = false;
    mockFetch(async () => {
      if (!serverReady) {
        throw new Error("ECONNREFUSED");
      }
      return new Response(JSON.stringify({ nodes: [], edges: [] }), { status: 200 });
    });

    const fakeChild = new FakeChildProcess();
    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "");
    const manager = new VibeTraceDaemonManager(client, {
      isPortAvailable: async () => true,
      resolveExecutable: () => ({ command: "vibetrace", args: ["serve", "--port", "8000"] }),
      spawn: (() => {
        setTimeout(() => {
          serverReady = true;
        }, 15);
        return fakeChild as any;
      }) as any,
      readyTimeoutMs: 500,
      pollIntervalMs: 10,
    });

    const transitions: DaemonConnectionState[] = [];
    manager.onDidChangeState((s) => transitions.push(s));

    const result = await manager.ensureDaemonRunning(8000);
    expect(result.success).toBe(true);
    expect(transitions.map((t) => t.status)).toEqual(["starting", "online"]);

    // Simulate unexpected mid-session crash
    fakeChild.emit("exit", 1, null);
    expect(transitions.at(-1)?.status).toBe("failed");
    expect(transitions.at(-1)?.source).toBe("exit");
    expect(transitions.at(-1)?.reason).toContain("exited unexpectedly");
    manager.dispose();
  });
});

describe("VibeTraceMapRoomWebviewProvider auth and offline UI", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vscodeTestState.reset();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  function createFakeWebviewView() {
    let messageCb: ((msg: any) => void) | undefined;
    const view: any = {
      webview: {
        html: "",
        options: {},
        onDidReceiveMessage: (cb: (msg: any) => void) => {
          messageCb = cb;
          return { dispose: () => {} };
        },
        postMessage: async () => true,
      },
      onDidDispose: () => ({ dispose: () => {} }),
      fireMessage: (msg: any) => messageCb?.(msg),
    };
    return view;
  }

  it("renders non-zero symbol and relation counts using Bearer auth when daemon is online", async () => {
    let graphAuthHeader: string | undefined;
    mockFetch(async (input: any, init?: RequestInit) => {
      const url = String(input);
      const headers = init?.headers as Record<string, string> | undefined;
      if (url.endsWith("/api/graph")) {
        graphAuthHeader = headers?.Authorization;
        return new Response(
          JSON.stringify({
            nodes: [{ id: "1" }, { id: "2" }, { id: "3" }, { id: "4" }],
            edges: [{ id: "e1" }, { id: "e2" }],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ is_federated: false }), { status: 200 });
    });

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "valid-bearer");
    const provider = new VibeTraceMapRoomWebviewProvider(client, "http://127.0.0.1:8000");
    const fakeView = createFakeWebviewView();

    provider.resolveWebviewView(fakeView, {} as any, {} as any);
    await provider.refresh();

    expect(graphAuthHeader).toBe("Bearer valid-bearer");
    expect(fakeView.webview.html).toContain(">Online<");
    expect(fakeView.webview.html).toContain('<span class="stat-num">4</span>');
    expect(fakeView.webview.html).toContain('<span class="stat-num">2</span>');
    expect(fakeView.webview.html).not.toContain('data-cmd="openMapRoomTab" disabled');
  });

  it("disables daemon-dependent buttons and renders recovery controls when offline", async () => {
    mockFetch(async () => {
      throw new Error("ECONNREFUSED");
    });

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "");
    const provider = new VibeTraceMapRoomWebviewProvider(client, "http://127.0.0.1:8000");
    const fakeView = createFakeWebviewView();

    provider.resolveWebviewView(fakeView, {} as any, {} as any);
    provider.updateConnectionState({
      status: "failed",
      reason: "Could not locate 'vibetrace' or 'uv' executable.",
      daemonUrl: "http://127.0.0.1:8000",
      port: 8000,
      updatedAt: Date.now(),
    });
    await provider.refresh();

    const html = fakeView.webview.html;
    expect(html).toContain("Could not locate &#39;vibetrace&#39; or &#39;uv&#39; executable.");
    expect(html).toContain('data-cmd="openMapRoomTab" disabled');
    expect(html).toContain('data-cmd="reindex" disabled');
    expect(html).toContain('data-cmd="openMapRoomExternal" disabled');
    expect(html).toContain('data-cmd="restartDaemon"');
    expect(html).toContain('data-cmd="showLogs"');

    // Verify recovery message dispatches commands
    await fakeView.fireMessage({ command: "restartDaemon" });
    await fakeView.fireMessage({ command: "showLogs" });
    expect(vscodeTestState.executedCommands.map((c) => c.command)).toEqual([
      "vibetrace.restartDaemon",
      "vibetrace.showDaemonLogs",
    ]);
  });
});

describe("VibeTraceReviewTreeProvider error and recovery items", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("renders offline error with recovery commands instead of Quality Gate: Ready", async () => {
    mockFetch(async () => {
      throw new Error("ECONNREFUSED");
    });

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "");
    const provider = new VibeTraceReviewTreeProvider(client);
    const items = await provider.getChildren();

    expect(items.length).toBeGreaterThanOrEqual(2);
    expect(items[0].label).toContain("Offline");
    expect(items.some((i) => i.label.includes("Quality Gate: Ready"))).toBe(false);
    expect(items[0].command?.command).toBe("vibetrace.restartDaemon");
    expect(items.some((i) => i.command?.command === "vibetrace.showDaemonLogs")).toBe(true);
  });

  it("renders HTTP 401 auth error item with restartDaemon recovery command", async () => {
    mockFetch(
      async () => new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 })
    );

    const client = new VibeTraceApiClient("http://127.0.0.1:8000", "wrong-token");
    const provider = new VibeTraceReviewTreeProvider(client);
    const items = await provider.getChildren();

    expect(items[0].label).toContain("Authentication Error");
    expect(items.some((i) => i.label.includes("Quality Gate: Ready"))).toBe(false);
    expect(items[0].command?.command).toBe("vibetrace.restartDaemon");
  });
});

describe("map_room_tab.ts URL sanitization, fallback UI, and auto-reload", () => {
  beforeEach(() => {
    vscodeTestState.reset();
  });

  afterEach(() => {
    for (const panel of [...vscodeTestState.createdPanels]) {
      panel.dispose();
    }
  });

  it("falls back to DEFAULT_DAEMON_PORT (8000) for invalid or non-loopback URLs", () => {
    expect(sanitizeDaemonUrl("not-a-valid-url")).toBe(`http://127.0.0.1:${DEFAULT_DAEMON_PORT}/`);
    expect(sanitizeDaemonUrl("https://evil.example.com:9000")).toBe(
      `http://127.0.0.1:${DEFAULT_DAEMON_PORT}/`
    );
    expect(sanitizeDaemonUrl("http://127.0.0.1:8005")).toBe("http://127.0.0.1:8005/");
    expect(sanitizeDaemonUrl("http://localhost:8000")).toBe("http://localhost:8000/");
  });

  it("renders fallback recovery view while offline and reloads iframe automatically when online", async () => {
    const fakeContext = {
      extensionUri: vscode.Uri.file("/fake/ext"),
    } as any;

    const panel = openMapRoomTab(fakeContext, "http://127.0.0.1:8000", "VibeTrace: Map Room", {
      status: "offline",
      reason: "VibeTrace daemon is unreachable.",
      daemonUrl: "http://127.0.0.1:8000",
      port: 8000,
      updatedAt: Date.now(),
    });

    expect(panel.webview.html).toContain("VibeTrace Daemon Offline");
    expect(panel.webview.html).toContain('data-cmd="restartDaemon"');
    expect(panel.webview.html).not.toContain("<iframe");

    // Transition to online should automatically swap to loopback iframe
    updateMapRoomTabState({
      status: "online",
      daemonUrl: "http://127.0.0.1:8000",
      port: 8000,
      updatedAt: Date.now(),
    });

    expect(panel.webview.html).toContain("<iframe");
    expect(panel.webview.html).toContain('src="http://127.0.0.1:8000/"');
    expect(panel.webview.html).toContain("frame-src http://127.0.0.1:8000");
  });
});
