import * as cp from "node:child_process";
import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as net from "node:net";
import * as os from "node:os";
import * as path from "node:path";
import * as vscode from "vscode";
import type { ApiHealthResult, VibeTraceApiClient } from "../client/api_client.js";

export type DaemonConnectionStatus = "starting" | "online" | "offline" | "auth_error" | "failed";

export type DaemonStateSource = "startup" | "exit" | "health_check" | "manual_restart" | "ws";

export interface DaemonConnectionState {
  status: DaemonConnectionStatus;
  reason?: string;
  daemonUrl: string;
  port: number;
  httpStatus?: number;
  source?: DaemonStateSource;
  updatedAt: number;
}

export interface DaemonStartResult {
  success: boolean;
  port: number;
  token?: string;
  state: DaemonConnectionState;
}

export interface DaemonManagerOptions {
  spawn?: typeof cp.spawn;
  resolveExecutable?: (
    workspaceRoot: string | undefined,
    port: number
  ) => { command: string; args: string[] } | null;
  isPortAvailable?: (port: number) => Promise<boolean>;
  findAvailablePort?: (startPort: number, maxAttempts?: number) => Promise<number>;
  readyTimeoutMs?: number;
  pollIntervalMs?: number;
}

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
  private readonly _onDidChangeState = new vscode.EventEmitter<DaemonConnectionState>();
  public readonly onDidChangeState: vscode.Event<DaemonConnectionState> =
    this._onDidChangeState.event;
  private state: DaemonConnectionState;
  private readonly spawnFn: typeof cp.spawn;
  private readonly resolveExecutableFn?: DaemonManagerOptions["resolveExecutable"];
  private readonly isPortAvailableFn: (port: number) => Promise<boolean>;
  private readonly findAvailablePortFn: (
    startPort: number,
    maxAttempts?: number
  ) => Promise<number>;
  private readonly readyTimeoutMs: number;
  private readonly pollIntervalMs: number;

  constructor(apiClient: VibeTraceApiClient, options: DaemonManagerOptions = {}) {
    this.apiClient = apiClient;
    this.outputChannel = vscode.window.createOutputChannel("VibeTrace Daemon");
    this.spawnFn = options.spawn ?? cp.spawn;
    this.resolveExecutableFn = options.resolveExecutable;
    this.isPortAvailableFn = options.isPortAvailable ?? isPortAvailable;
    this.findAvailablePortFn = options.findAvailablePort ?? findAvailablePort;
    this.readyTimeoutMs = options.readyTimeoutMs ?? 15000;
    this.pollIntervalMs = options.pollIntervalMs ?? 600;
    this.state = {
      status: "offline",
      daemonUrl: this.apiClient.getBaseUrl(),
      port: this.activePort,
      updatedAt: Date.now(),
    };
  }

  public getActivePort(): number {
    return this.activePort;
  }

  public getState(): DaemonConnectionState {
    return { ...this.state };
  }

  public showLogs(): void {
    this.outputChannel.show(true);
  }

  public updateState(
    next: Partial<Omit<DaemonConnectionState, "updatedAt">> & {
      status: DaemonConnectionStatus;
    }
  ): DaemonConnectionState {
    this.state = {
      status: next.status,
      reason: next.reason,
      daemonUrl: next.daemonUrl ?? this.apiClient.getBaseUrl(),
      port: next.port ?? this.activePort,
      httpStatus: next.httpStatus,
      source: next.source,
      updatedAt: Date.now(),
    };
    this._onDidChangeState.fire(this.getState());
    return this.getState();
  }

  public applyHealthResult(
    health: ApiHealthResult,
    source: DaemonStateSource = "health_check"
  ): DaemonConnectionState {
    if (health.status === "online") {
      return this.updateState({
        status: "online",
        reason: undefined,
        httpStatus: health.httpStatus ?? 200,
        source,
      });
    }
    if (health.status === "auth_error") {
      return this.updateState({
        status: "auth_error",
        reason:
          health.message ??
          "API token rejected (HTTP 401). Restart the managed daemon or check VIBETRACE_API_TOKEN.",
        httpStatus: health.httpStatus ?? 401,
        source,
      });
    }
    if (health.status === "server_error") {
      return this.updateState({
        status: "failed",
        reason: health.message ?? "VibeTrace daemon returned an error response.",
        httpStatus: health.httpStatus,
        source,
      });
    }
    return this.updateState({
      status: "offline",
      reason:
        health.message ?? `VibeTrace daemon is unreachable at ${this.apiClient.getBaseUrl()}.`,
      source,
    });
  }

  public async checkConnection(
    source: DaemonStateSource = "health_check"
  ): Promise<DaemonConnectionState> {
    const health = await this.apiClient.checkHealth();
    return this.applyHealthResult(health, source);
  }

  public async restartDaemon(requestedPort?: number): Promise<DaemonStartResult> {
    const targetPort = requestedPort ?? this.activePort;
    this.outputChannel.appendLine(`[Info] Restarting VibeTrace daemon on port ${targetPort}...`);
    this.stopManagedDaemonProcess();
    return this.ensureDaemonRunning(targetPort, "manual_restart");
  }

  public async ensureDaemonRunning(
    requestedPort = DEFAULT_DAEMON_PORT,
    source: DaemonStateSource = "startup"
  ): Promise<DaemonStartResult> {
    this.updateState({
      status: "starting",
      reason: "Connecting to VibeTrace daemon...",
      port: requestedPort,
      daemonUrl: this.apiClient.getBaseUrl(),
      source,
    });

    const initialHealth = await this.apiClient.checkHealth();
    if (initialHealth.status === "online") {
      this.outputChannel.appendLine(
        `[Info] Connected to existing VibeTrace daemon on port ${requestedPort}.`
      );
      this.activePort = requestedPort;
      const state = this.updateState({
        status: "online",
        reason: undefined,
        port: requestedPort,
        daemonUrl: this.apiClient.getBaseUrl(),
        httpStatus: initialHealth.httpStatus ?? 200,
        source,
      });
      return {
        success: true,
        port: requestedPort,
        token: this.apiClient.getApiToken(),
        state,
      };
    }

    if (initialHealth.status === "auth_error") {
      const reason =
        initialHealth.message ??
        "API token rejected (HTTP 401). Restart the managed daemon or check VIBETRACE_API_TOKEN.";
      this.outputChannel.appendLine(`[Error] ${reason}`);
      const state = this.updateState({
        status: "auth_error",
        reason,
        port: requestedPort,
        daemonUrl: this.apiClient.getBaseUrl(),
        httpStatus: 401,
        source,
      });
      return { success: false, port: requestedPort, state };
    }

    let port = requestedPort;
    try {
      const available = await this.isPortAvailableFn(port);
      if (!available) {
        this.outputChannel.appendLine(
          `[Warning] Port ${port} is occupied. Searching for next available port...`
        );
        port = await this.findAvailablePortFn(port + 1);
        this.outputChannel.appendLine(`[Info] Selected open port: ${port}`);
      }
    } catch (err) {
      const reason = `Failed to allocate an open port for VibeTrace daemon: ${
        err instanceof Error ? err.message : String(err)
      }`;
      this.outputChannel.appendLine(`[Error] ${reason}`);
      const state = this.updateState({
        status: "failed",
        reason,
        port,
        daemonUrl: this.apiClient.getBaseUrl(),
        source,
      });
      return { success: false, port, state };
    }

    const sessionToken =
      this.apiClient.getApiToken() || crypto.randomBytes(32).toString("base64url");
    this.activePort = port;
    const daemonUrl = `http://127.0.0.1:${port}`;
    this.apiClient.updateBaseUrl(daemonUrl);
    this.apiClient.updateApiToken(sessionToken);

    this.outputChannel.appendLine(`[Info] Spawning background VibeTrace daemon on ${daemonUrl}...`);
    const workspaceRoot = this.getWorkspaceRoot();
    const trusted = isWorkspaceTrusted(workspaceRoot);

    const spawnConfig = this.resolveExecutableFn
      ? this.resolveExecutableFn(workspaceRoot, port)
      : this.resolveExecutable(workspaceRoot, port);
    if (!spawnConfig) {
      const reason =
        workspaceRoot && !trusted
          ? "Workspace is not trusted by VS Code and ~/.vibetrace/trusted_repos.json. Skipping workspace-local daemon auto-start. Trust this workspace and repository (or install a global 'vibetrace' binary outside the workspace) to enable auto-start."
          : "Could not locate 'vibetrace' or 'uv' executable. Install VibeTrace or run 'uv run vibetrace serve' manually.";
      this.outputChannel.appendLine(`[Warning] ${reason}`);
      const state = this.updateState({
        status: "failed",
        reason,
        port,
        daemonUrl,
        source,
      });
      return { success: false, port, state };
    }

    this.outputChannel.appendLine(
      `[Info] Launching: ${spawnConfig.command} ${spawnConfig.args.join(" ")}`
    );

    try {
      let startupFinished = false;
      let earlyFailureReason: string | null = null;

      const child = this.spawnFn(spawnConfig.command, spawnConfig.args, {
        cwd: workspaceRoot || process.cwd(),
        env: {
          ...process.env,
          PYTHONUNBUFFERED: "1",
          VIBETRACE_API_TOKEN: sessionToken,
        },
        stdio: ["ignore", "pipe", "pipe"],
        shell: false,
      });
      this.daemonProcess = child;

      child.stdout?.on("data", (chunk: Buffer) => {
        this.outputChannel.append(chunk.toString());
      });

      child.stderr?.on("data", (chunk: Buffer) => {
        this.outputChannel.append(chunk.toString());
      });

      child.on("error", (err: Error) => {
        const reason = `Failed to spawn VibeTrace daemon (${spawnConfig.command}): ${err.message}`;
        this.outputChannel.appendLine(`[Error] ${reason}`);
        if (this.daemonProcess === child) {
          this.daemonProcess = null;
        }
        if (!startupFinished) {
          earlyFailureReason = reason;
        } else if (!this.isShuttingDown) {
          this.updateState({
            status: "failed",
            reason,
            port,
            daemonUrl,
            source: "exit",
          });
        }
      });

      child.on("exit", (code, signal) => {
        if (this.daemonProcess === child) {
          this.daemonProcess = null;
        }
        if (this.isShuttingDown) {
          return;
        }
        const detail = `VibeTrace daemon exited unexpectedly (code: ${code ?? "null"}, signal: ${signal ?? "none"}).`;
        this.outputChannel.appendLine(`[Warning] ${detail}`);
        if (!startupFinished) {
          if (!earlyFailureReason) {
            earlyFailureReason = detail;
          }
        } else {
          this.updateState({
            status: "failed",
            reason: detail,
            port,
            daemonUrl,
            source: "exit",
          });
        }
      });

      // Poll until ready
      const waitResult = await this.waitForReady(this.readyTimeoutMs, () => earlyFailureReason);
      startupFinished = true;

      if (waitResult.status === "online") {
        this.outputChannel.appendLine(`[Success] VibeTrace daemon active on port ${port}.`);
        const state = this.updateState({
          status: "online",
          reason: undefined,
          port,
          daemonUrl,
          httpStatus: 200,
          source,
        });
        this.checkAutoIndex();
        return { success: true, port, token: sessionToken, state };
      }

      if (waitResult.status === "auth_error") {
        const reason =
          waitResult.reason ??
          "API token rejected (HTTP 401). Restart the managed daemon or check VIBETRACE_API_TOKEN.";
        this.outputChannel.appendLine(`[Error] ${reason}`);
        const state = this.updateState({
          status: "auth_error",
          reason,
          port,
          daemonUrl,
          httpStatus: 401,
          source,
        });
        return { success: false, port, state };
      }

      const failureReason =
        waitResult.reason ??
        `Timed out after ${Math.round(this.readyTimeoutMs / 1000)}s waiting for VibeTrace daemon to start.`;
      this.outputChannel.appendLine(`[Error] ${failureReason}`);
      this.stopManagedDaemonProcess();
      const state = this.updateState({
        status: "failed",
        reason: failureReason,
        port,
        daemonUrl,
        source,
      });
      return { success: false, port, state };
    } catch (err) {
      const reason = `Failed to spawn VibeTrace daemon: ${
        err instanceof Error ? err.message : String(err)
      }`;
      this.outputChannel.appendLine(`[Error] ${reason}`);
      const state = this.updateState({
        status: "failed",
        reason,
        port,
        daemonUrl,
        source,
      });
      return { success: false, port, state };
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

  private async waitForReady(
    timeoutMs: number,
    getEarlyFailure: () => string | null
  ): Promise<{ status: "online" | "auth_error" | "failed"; reason?: string }> {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const earlyFailure = getEarlyFailure();
      if (earlyFailure) {
        return { status: "failed", reason: earlyFailure };
      }
      const health = await this.apiClient.checkHealth();
      if (health.status === "online") {
        return { status: "online" };
      }
      if (health.status === "auth_error") {
        return { status: "auth_error", reason: health.message };
      }
      await new Promise((r) => setTimeout(r, this.pollIntervalMs));
    }
    const earlyFailure = getEarlyFailure();
    if (earlyFailure) {
      return { status: "failed", reason: earlyFailure };
    }
    return { status: "failed" };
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

  private stopManagedDaemonProcess(): void {
    if (!this.daemonProcess) return;
    const prevShuttingDown = this.isShuttingDown;
    this.isShuttingDown = true;
    try {
      this.terminateDaemonProcess();
    } finally {
      this.isShuttingDown = prevShuttingDown;
    }
  }

  private terminateDaemonProcess(): void {
    if (!this.daemonProcess) return;
    try {
      if (process.platform === "win32" && this.daemonProcess.pid) {
        try {
          cp.execFileSync("taskkill", ["/F", "/T", "/PID", String(this.daemonProcess.pid)], {
            stdio: "ignore",
          });
        } catch {
          this.daemonProcess.kill("SIGTERM");
        }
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
    this._onDidChangeState.dispose();
    this.outputChannel.dispose();
  }
}
