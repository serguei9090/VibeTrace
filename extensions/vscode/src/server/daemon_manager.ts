import * as cp from "node:child_process";
import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as net from "node:net";
import * as os from "node:os";
import * as path from "node:path";
import * as vscode from "vscode";
import type { VibeTraceApiClient } from "../client/api_client.js";

export function getTrustStorePath(): string {
  const envHome =
    process.platform === "win32" ? process.env.USERPROFILE || process.env.HOME : process.env.HOME;
  const homeDir = envHome && envHome.trim().length > 0 ? envHome : os.homedir();
  return path.join(homeDir, ".vibetrace", "trusted_repos.json");
}

export function normalizePathForComparison(
  filePath: string,
  platform: NodeJS.Platform = process.platform
): string {
  const normalized = path.normalize(filePath);
  if (platform === "win32") {
    return normalized
      .replace(/^([A-Za-z]):/, (_, drive: string) => `${drive.toLowerCase()}:`)
      .toLowerCase();
  }
  return normalized;
}

function canonicalizeExistingPath(filePath: string): string | null {
  try {
    return normalizePathForComparison(fs.realpathSync(filePath));
  } catch {
    return null;
  }
}

function isSubPath(target: string, root: string): boolean {
  const rel = path.relative(root, target);
  return rel === "" || (!rel.startsWith(`..${path.sep}`) && rel !== ".." && !path.isAbsolute(rel));
}

export function isPathInsideWorkspace(candidatePath: string, workspaceRoot: string): boolean {
  const absCandidate = normalizePathForComparison(path.resolve(candidatePath));
  const absRoot = normalizePathForComparison(path.resolve(workspaceRoot));
  if (isSubPath(absCandidate, absRoot)) {
    return true;
  }

  const realRoot = canonicalizeExistingPath(workspaceRoot);
  if (realRoot && isSubPath(absCandidate, realRoot)) {
    return true;
  }

  const realCandidate = canonicalizeExistingPath(candidatePath);
  if (realCandidate) {
    if (isSubPath(realCandidate, absRoot)) {
      return true;
    }
    if (realRoot && isSubPath(realCandidate, realRoot)) {
      return true;
    }
  }

  return false;
}

function loadTrustedRoots(): string[] {
  const storePath = getTrustStorePath();
  let rawText: string;
  try {
    if (!fs.statSync(storePath).isFile()) {
      return [];
    }
    rawText = fs.readFileSync(storePath, "utf-8");
  } catch {
    return [];
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    return [];
  }

  let entries: unknown;
  if (Array.isArray(parsed)) {
    entries = parsed;
  } else if (parsed && typeof parsed === "object") {
    entries = (parsed as { trusted_roots?: unknown }).trusted_roots;
  } else {
    return [];
  }

  if (!Array.isArray(entries)) {
    return [];
  }

  return entries.filter(
    (item): item is string => typeof item === "string" && item.trim().length > 0
  );
}

export function isRepoInTrustStore(workspaceRoot: string): boolean {
  const canonicalRoot = canonicalizeExistingPath(workspaceRoot);
  if (!canonicalRoot) {
    return false;
  }

  for (const entry of loadTrustedRoots()) {
    const canonicalEntry = canonicalizeExistingPath(entry);
    if (canonicalEntry && canonicalEntry === canonicalRoot) {
      return true;
    }
  }

  return false;
}

export function isWorkspaceTrusted(workspaceRoot: string | undefined): boolean {
  if (vscode.workspace.isTrusted !== true) {
    return false;
  }
  if (!workspaceRoot) {
    return false;
  }
  return isRepoInTrustStore(workspaceRoot);
}

function isExecutableFile(candidatePath: string): boolean {
  try {
    if (!fs.statSync(candidatePath).isFile()) {
      return false;
    }
    if (process.platform !== "win32") {
      fs.accessSync(candidatePath, fs.constants.X_OK);
    }
    return true;
  } catch {
    return false;
  }
}

export function findSystemExecutable(
  binaryName: string,
  workspaceRoot: string | undefined,
  requireOutsideWorkspace: boolean
): string | null {
  const envPath = process.env.PATH || "";
  if (!envPath) {
    return null;
  }

  const dirs = envPath.split(path.delimiter).filter((dir) => dir.length > 0);
  const candidateNames =
    process.platform === "win32"
      ? [
          binaryName,
          ...(process.env.PATHEXT || ".COM;.EXE;.BAT;.CMD")
            .split(";")
            .filter((ext) => ext.length > 0)
            .map((ext) => `${binaryName}${ext.toLowerCase()}`),
        ]
      : [binaryName];

  for (const dir of dirs) {
    for (const name of candidateNames) {
      const candidatePath = path.join(dir, name);
      if (!isExecutableFile(candidatePath)) {
        continue;
      }

      const resolvedPath = canonicalizeExistingPath(candidatePath);
      if (!resolvedPath) {
        continue;
      }

      if (
        requireOutsideWorkspace &&
        workspaceRoot &&
        isPathInsideWorkspace(candidatePath, workspaceRoot)
      ) {
        continue;
      }

      return fs.realpathSync(candidatePath);
    }
  }

  return null;
}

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
    const trusted = isWorkspaceTrusted(workspaceRoot);

    const spawnConfig = this.resolveExecutable(workspaceRoot, port);
    if (!spawnConfig) {
      if (workspaceRoot && !trusted) {
        this.outputChannel.appendLine(
          "[Warning] Workspace is not trusted by VS Code and ~/.vibetrace/trusted_repos.json. Skipping workspace-local daemon auto-start. Trust this workspace and repository (or install a global 'vibetrace' binary outside the workspace) to enable auto-start."
        );
      } else {
        this.outputChannel.appendLine(
          "[Warning] Could not locate 'vibetrace' or 'uv' executable. Please run 'uv run vibetrace serve' manually."
        );
      }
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
    const trusted = isWorkspaceTrusted(workspaceRoot);

    if (workspaceRoot && trusted) {
      // 1. Check workspace .venv (Windows Scripts, Unix bin) only for trusted repositories
      const venvWin = path.join(workspaceRoot, ".venv", "Scripts", "vibetrace.exe");
      const venvUnix = path.join(workspaceRoot, ".venv", "bin", "vibetrace");
      if (fs.existsSync(venvWin)) {
        return { command: venvWin, args: ["serve", "--port", String(port)] };
      }
      if (fs.existsSync(venvUnix)) {
        return { command: venvUnix, args: ["serve", "--port", String(port)] };
      }

      // 2. Check if uv is available in PATH (only when workspace is trusted, since uv run executes project scripts)
      const uvPath = findSystemExecutable("uv", workspaceRoot, false);
      if (uvPath) {
        return { command: uvPath, args: ["run", "vibetrace", "serve", "--port", String(port)] };
      }
    }

    // 3. Fall back to a verified system vibetrace binary (must lie outside workspaceRoot when untrusted)
    const systemVibetrace = findSystemExecutable("vibetrace", workspaceRoot, !trusted);
    if (systemVibetrace) {
      return { command: systemVibetrace, args: ["serve", "--port", String(port)] };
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
