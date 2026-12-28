import { afterEach, beforeEach, describe, expect, it } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import * as vscode from "vscode";
import { VibeTraceApiClient } from "../../client/api_client.js";
import {
  findAvailablePort,
  isPathInsideWorkspace,
  isRepoInTrustStore,
  isWorkspaceTrusted,
  normalizePathForComparison,
  VibeTraceDaemonManager,
} from "../../server/daemon_manager.js";

function createCanaryExecutable(scriptPath: string, markerFile: string, content: string): void {
  fs.mkdirSync(path.dirname(scriptPath), { recursive: true });
  const script = `#!/bin/sh\nprintf '%s' '${content}' > '${markerFile}'\n`;
  fs.writeFileSync(scriptPath, script, { mode: 0o755 });
  fs.chmodSync(scriptPath, 0o755);
}

describe("VibeTraceDaemonManager workspace and repository trust", () => {
  let tempRoot: string;
  let tempHome: string;
  let tempWorkspace: string;
  let tempPathDir: string;
  let originalHome: string | undefined;
  let originalUserProfile: string | undefined;
  let originalPath: string | undefined;
  let originalIsTrusted: boolean | undefined;
  let originalWorkspaceFolders: readonly vscode.WorkspaceFolder[] | undefined;

  beforeEach(() => {
    tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "vibetrace-trust-test-"));
    tempHome = path.join(tempRoot, "home");
    tempWorkspace = path.join(tempRoot, "workspace");
    tempPathDir = path.join(tempRoot, "bin");
    fs.mkdirSync(tempHome, { recursive: true });
    fs.mkdirSync(tempWorkspace, { recursive: true });
    fs.mkdirSync(tempPathDir, { recursive: true });

    originalHome = process.env.HOME;
    originalUserProfile = process.env.USERPROFILE;
    originalPath = process.env.PATH;
    process.env.HOME = tempHome;
    process.env.USERPROFILE = tempHome;
    process.env.PATH = tempPathDir;

    const ws = vscode.workspace as any;
    originalIsTrusted = ws.isTrusted;
    originalWorkspaceFolders = ws.workspaceFolders;
    ws.isTrusted = false;
    ws.workspaceFolders = [{ uri: { fsPath: tempWorkspace } }];

    const win = vscode.window as any;
    if (!win.createOutputChannel) {
      win.createOutputChannel = () => ({
        append: () => {},
        appendLine: () => {},
        dispose: () => {},
      });
    }
  });

  afterEach(() => {
    if (originalHome === undefined) {
      delete process.env.HOME;
    } else {
      process.env.HOME = originalHome;
    }
    if (originalUserProfile === undefined) {
      delete process.env.USERPROFILE;
    } else {
      process.env.USERPROFILE = originalUserProfile;
    }
    if (originalPath === undefined) {
      delete process.env.PATH;
    } else {
      process.env.PATH = originalPath;
    }

    const ws = vscode.workspace as any;
    ws.isTrusted = originalIsTrusted;
    ws.workspaceFolders = originalWorkspaceFolders;

    fs.rmSync(tempRoot, { recursive: true, force: true });
  });

  it("does not spawn workspace .venv/bin/vibetrace when vscode.workspace.isTrusted is false", async () => {
    const markerFile = path.join(tempRoot, "canary_untrusted.txt");
    const venvBin = path.join(tempWorkspace, ".venv", "bin", "vibetrace");
    createCanaryExecutable(venvBin, markerFile, "CANARY_VENV_EXECUTED");

    const freePort = await findAvailablePort(48100);
    const client = new VibeTraceApiClient(`http://127.0.0.1:${freePort}`);
    const manager = new VibeTraceDaemonManager(client);

    try {
      const result = await manager.ensureDaemonRunning(freePort);
      expect(result.success).toBe(false);
      expect(fs.existsSync(markerFile)).toBe(false);
    } finally {
      manager.dispose();
    }
  });

  it("does not spawn workspace .venv/bin/vibetrace when isTrusted is true but trusted_repos.json is empty", async () => {
    (vscode.workspace as any).isTrusted = true;
    const trustDir = path.join(tempHome, ".vibetrace");
    fs.mkdirSync(trustDir, { recursive: true });
    fs.writeFileSync(
      path.join(trustDir, "trusted_repos.json"),
      JSON.stringify({ trusted_roots: [] }),
      "utf-8"
    );

    const markerFile = path.join(tempRoot, "canary_not_in_store.txt");
    const venvBin = path.join(tempWorkspace, ".venv", "bin", "vibetrace");
    createCanaryExecutable(venvBin, markerFile, "CANARY_VENV_EXECUTED");

    const freePort = await findAvailablePort(48150);
    const client = new VibeTraceApiClient(`http://127.0.0.1:${freePort}`);
    const manager = new VibeTraceDaemonManager(client);

    try {
      const result = await manager.ensureDaemonRunning(freePort);
      expect(result.success).toBe(false);
      expect(fs.existsSync(markerFile)).toBe(false);
    } finally {
      manager.dispose();
    }
  });

  it("treats malformed trusted_repos.json as untrusted", () => {
    (vscode.workspace as any).isTrusted = true;
    const trustDir = path.join(tempHome, ".vibetrace");
    fs.mkdirSync(trustDir, { recursive: true });
    fs.writeFileSync(path.join(trustDir, "trusted_repos.json"), "{not-valid-json", "utf-8");

    expect(isRepoInTrustStore(tempWorkspace)).toBe(false);
    expect(isWorkspaceTrusted(tempWorkspace)).toBe(false);
  });

  it("does not execute uv run in an untrusted workspace even when uv is on PATH", async () => {
    const markerFile = path.join(tempRoot, "canary_uv.txt");
    const fakeUv = path.join(tempPathDir, "uv");
    createCanaryExecutable(fakeUv, markerFile, "CANARY_UV_EXECUTED");

    const freePort = await findAvailablePort(48200);
    const client = new VibeTraceApiClient(`http://127.0.0.1:${freePort}`);
    const manager = new VibeTraceDaemonManager(client);

    try {
      const result = await manager.ensureDaemonRunning(freePort);
      expect(result.success).toBe(false);
      expect(fs.existsSync(markerFile)).toBe(false);
    } finally {
      manager.dispose();
    }
  });

  it("rejects symlinked PATH entries pointing inside an untrusted workspace", async () => {
    const markerFile = path.join(tempRoot, "canary_symlink.txt");
    const venvBin = path.join(tempWorkspace, ".venv", "bin", "vibetrace");
    createCanaryExecutable(venvBin, markerFile, "CANARY_SYMLINK_EXECUTED");

    const symlinkInPath = path.join(tempPathDir, "vibetrace");
    fs.symlinkSync(venvBin, symlinkInPath);

    expect(isPathInsideWorkspace(symlinkInPath, tempWorkspace)).toBe(true);

    const freePort = await findAvailablePort(48250);
    const client = new VibeTraceApiClient(`http://127.0.0.1:${freePort}`);
    const manager = new VibeTraceDaemonManager(client);

    try {
      const result = await manager.ensureDaemonRunning(freePort);
      expect(result.success).toBe(false);
      expect(fs.existsSync(markerFile)).toBe(false);
    } finally {
      manager.dispose();
    }
  });

  it("falls back to a verified global vibetrace binary outside an untrusted workspace", () => {
    const markerFile = path.join(tempRoot, "global_marker.txt");
    const globalBin = path.join(tempPathDir, "vibetrace");
    createCanaryExecutable(globalBin, markerFile, "GLOBAL_BIN");

    const client = new VibeTraceApiClient("http://127.0.0.1:48300");
    const manager = new VibeTraceDaemonManager(client);

    try {
      const resolved = (manager as any).resolveExecutable(tempWorkspace, 48300);
      expect(resolved).not.toBeNull();
      expect(resolved.command).toBe(fs.realpathSync(globalBin));
      expect(resolved.args).toEqual(["serve", "--port", "48300"]);
    } finally {
      manager.dispose();
    }
  });

  it("resolves workspace .venv/bin/vibetrace when both VS Code trust and trusted_repos.json allow it", () => {
    (vscode.workspace as any).isTrusted = true;
    const trustDir = path.join(tempHome, ".vibetrace");
    fs.mkdirSync(trustDir, { recursive: true });
    fs.writeFileSync(
      path.join(trustDir, "trusted_repos.json"),
      JSON.stringify({ trusted_roots: [tempWorkspace] }),
      "utf-8"
    );

    const markerFile = path.join(tempRoot, "trusted_marker.txt");
    const venvBin = path.join(tempWorkspace, ".venv", "bin", "vibetrace");
    createCanaryExecutable(venvBin, markerFile, "TRUSTED_VENV");

    const client = new VibeTraceApiClient("http://127.0.0.1:48350");
    const manager = new VibeTraceDaemonManager(client);

    try {
      expect(isWorkspaceTrusted(tempWorkspace)).toBe(true);
      const resolved = (manager as any).resolveExecutable(tempWorkspace, 48350);
      expect(resolved).toEqual({
        command: venvBin,
        args: ["serve", "--port", "48350"],
      });
    } finally {
      manager.dispose();
    }
  });

  it("normalizes Windows drive-letter casing for canonical path comparisons", () => {
    expect(normalizePathForComparison("C:\\Users\\Dev\\Repo", "win32")).toBe(
      normalizePathForComparison("c:\\Users\\Dev\\Repo", "win32")
    );
  });
});
