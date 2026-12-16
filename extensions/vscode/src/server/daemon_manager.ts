import * as cp from "node:child_process";
import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as net from "node:net";
import * as path from "node:path";
import * as vscode from "vscode";
import type { VibeTraceApiClient } from "../client/api_client.js";

export async function isPortAvailable(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.once("listening", () => {
      server.close(() => resolve(true));
    });
    server.listen(port, "127.0.0.1");
  });
}

export const DEFAULT_DAEMON_PORT = 8000;

export async function findAvailablePort(startPort: number, maxAttempts = 30): Promise<number> {
  for (let p = startPort; p < startPort + maxAttempts; p++) {
    if (await isPortAvailable(p)) {
      return p;
    }
  }
  throw new Error(`Could not find an available port after ${maxAttempts} attempts.`);
}

export class VibeTraceDaemonManager implements vscode.Disposable {
  private apiClient: VibeTraceApiClient;
  private outputChannel: vscode.OutputChannel;
  private daemonProcess: cp.ChildProcess | null = null;
  private isShuttingDown = false;
  private activePort = DEFAULT_DAEMON_PORT;

  constructor(apiClient: VibeTraceApiClient) {
    this.apiClient = apiClient;
    this.outputChannel = vscode.window.createOutputChannel("VibeTrace Daemon");
  }

  public getActivePort(): number {
    return this.activePort;
  }

  public async ensureDaemonRunning(
    requestedPort = DEFAULT_DAEMON_PORT
  ): Promise<{ success: boolean; port: number; token?: string }> {
    if (await this.apiClient.isAvailable()) {
      this.outputChannel.appendLine(
        `[Info] Connected to existing VibeTrace daemon on port ${requestedPort}.`
      );
      this.activePort = requestedPort;
      return { success: true, port: requestedPort, token: this.apiClient.getApiToken() };
    }

    let port = requestedPort;
    const available = await isPortAvailable(port);
    if (!available) {
      this.outputChannel.appendLine(
        `[Warning] Port ${port} is occupied. Searching for next available port...`
      );
      port = await findAvailablePort(port + 1);
      this.outputChannel.appendLine(`[Info] Selected open port: ${port}`);
    }

    const sessionToken =
      this.apiClient.getApiToken() || crypto.randomBytes(32).toString("base64url");
    this.activePort = port;
    this.apiClient.updateBaseUrl(`http://127.0.0.1:${port}`);
    this.apiClient.updateApiToken(sessionToken);

    this.outputChannel.appendLine(
      `[Info] Spawning background VibeTrace daemon on http://127.0.0.1:${port}...`
    );
    const workspaceRoot = this.getWorkspaceRoot();

    const spawnConfig = this.resolveExecutable(workspaceRoot, port);
    if (!spawnConfig) {
      this.outputChannel.appendLine(
        "[Warning] Could not locate 'vibetrace' or 'uv' executable. Please run 'uv run vibetrace serve' manually."
      );
      return { success: false, port };
    }

    this.outputChannel.appendLine(
      `[Info] Launching: ${spawnConfig.command} ${spawnConfig.args.join(" ")}`
    );

    try {
      this.daemonProcess = cp.spawn(spawnConfig.command, spawnConfig.args, {
        cwd: workspaceRoot || process.cwd(),
        env: {
          ...process.env,
          PYTHONUNBUFFERED: "1",
          VIBETRACE_API_TOKEN: sessionToken,
        },
        stdio: ["ignore", "pipe", "pipe"],
        shell: false,
      });

      this.daemonProcess.stdout?.on("data", (chunk: Buffer) => {
        this.outputChannel.append(chunk.toString());
      });

      this.daemonProcess.stderr?.on("data", (chunk: Buffer) => {
        this.outputChannel.append(chunk.toString());
      });

      this.daemonProcess.on("exit", (code, signal) => {
        if (!this.isShuttingDown) {
          this.outputChannel.appendLine(
            `[Warning] Daemon process exited unexpectedly (code: ${code}, signal: ${signal}).`
          );
        }
        this.daemonProcess = null;
      });

      // Poll until ready
      const ready = await this.waitForReady(15000);
      if (ready) {
        this.outputChannel.appendLine(`[Success] VibeTrace daemon active on port ${port}.`);
        this.checkAutoIndex();
        return { success: true, port, token: sessionToken };
      }
      this.outputChannel.appendLine("[Error] Timed out waiting for VibeTrace daemon to start.");
      this.terminateDaemonProcess();
      return { success: false, port };
    } catch (err) {
      this.outputChannel.appendLine(`[Error] Failed to spawn VibeTrace daemon: ${err}`);
      return { success: false, port };
    }
  }

  private resolveExecutable(
    workspaceRoot: string | undefined,
    port: number
  ): { command: string; args: string[] } | null {
    if (workspaceRoot) {
      // 1. Check workspace .venv (Windows Scripts, Unix bin)
      const venvWin = path.join(workspaceRoot, ".venv", "Scripts", "vibetrace.exe");
      const venvUnix = path.join(workspaceRoot, ".venv", "bin", "vibetrace");
      if (fs.existsSync(venvWin)) {
        return { command: venvWin, args: ["serve", "--port", String(port)] };
      }
      if (fs.existsSync(venvUnix)) {
        return { command: venvUnix, args: ["serve", "--port", String(port)] };
      }
    }

    // 2. Check if uv is available in PATH
    try {
      cp.execSync(process.platform === "win32" ? "where.exe uv" : "which uv", { stdio: "ignore" });
      return { command: "uv", args: ["run", "vibetrace", "serve", "--port", String(port)] };
    } catch {
      // Fall through
    }

    // 3. Check if vibetrace is in PATH directly
    try {
      cp.execSync(process.platform === "win32" ? "where.exe vibetrace" : "which vibetrace", {
        stdio: "ignore",
      });
      return { command: "vibetrace", args: ["serve", "--port", String(port)] };
    } catch {
      // Fall through
    }

    return null;
  }

  private async waitForReady(timeoutMs: number): Promise<boolean> {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      if (await this.apiClient.isAvailable()) {
        return true;
      }
      await new Promise((r) => setTimeout(r, 600));
    }
    return false;
  }

  private async checkAutoIndex(): Promise<void> {
    const root = this.getWorkspaceRoot();
    if (!root) return;

    const dbPath = path.join(root, ".vibetrace", "vibetrace.db");
    if (!fs.existsSync(dbPath)) {
      this.outputChannel.appendLine(
        "[Info] Workspace not yet indexed. Triggering initial background index..."
      );
      vscode.window.withProgress(
        {
          location: vscode.ProgressLocation.Window,
          title: "VibeTrace: Indexing workspace code graph...",
        },
        async () => {
          const res = await this.apiClient.reindex(undefined, true);
          if (res) {
            this.outputChannel.appendLine(
              `[Success] Initial indexing complete. (${res.nodes_indexed ?? 0} nodes indexed)`
            );
          }
        }
      );
    }
  }

  private getWorkspaceRoot(): string | undefined {
    if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
      return vscode.workspace.workspaceFolders[0].uri.fsPath;
    }
    return undefined;
  }

  private terminateDaemonProcess(): void {
    if (!this.daemonProcess) return;
    try {
      if (process.platform === "win32" && this.daemonProcess.pid) {
        cp.execFileSync("taskkill", ["/F", "/T", "/PID", String(this.daemonProcess.pid)], {
          stdio: "ignore",
        });
      } else {
        this.daemonProcess.kill("SIGTERM");
      }
    } catch {
      // Safe kill
    }
    this.daemonProcess = null;
  }

  public dispose(): void {
    this.isShuttingDown = true;
    if (this.daemonProcess) {
      this.outputChannel.appendLine("[Info] Terminating VibeTrace background daemon...");
      this.terminateDaemonProcess();
    }
    this.outputChannel.dispose();
  }
}
