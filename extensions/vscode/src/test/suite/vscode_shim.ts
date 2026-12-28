import { mock } from "bun:test";

export const vscodeTestState = {
  outputChannels: [] as Array<{
    name: string;
    lines: string[];
    shown: boolean;
    disposed: boolean;
    append: (value: string) => void;
    appendLine: (value: string) => void;
    show: (preserveFocus?: boolean) => void;
    dispose: () => void;
  }>,
  executedCommands: [] as Array<{ command: string; args: unknown[] }>,
  registeredCommands: new Map<string, (...args: unknown[]) => unknown>(),
  warningMessages: [] as Array<{ message: string; items: string[] }>,
  warningResponse: undefined as string | undefined,
  createdPanels: [] as Array<{
    viewType: string;
    title: string;
    options: unknown;
    iconPath?: unknown;
    revealed: boolean;
    disposed: boolean;
    webview: {
      html: string;
      options: unknown;
      onDidReceiveMessage: (cb: (msg: any) => void) => { dispose: () => void };
      postMessage: (msg: any) => Promise<boolean>;
      fireMessage: (msg: any) => void;
    };
    reveal: () => void;
    onDidDispose: (cb: () => void) => { dispose: () => void };
    dispose: () => void;
  }>,
  statusBarItems: [] as Array<{
    text: string;
    tooltip: string;
    command?: string;
    shown: boolean;
    show: () => void;
    dispose: () => void;
  }>,
  reset() {
    this.outputChannels.length = 0;
    this.executedCommands.length = 0;
    this.registeredCommands.clear();
    this.warningMessages.length = 0;
    this.warningResponse = undefined;
    this.createdPanels.length = 0;
    this.statusBarItems.length = 0;
  },
};

mock.module("vscode", () => {
  return {
    EventEmitter: class<T = any> {
      private listeners = new Set<(e: T) => void>();
      event = (listener: (e: T) => void) => {
        this.listeners.add(listener);
        return {
          dispose: () => {
            this.listeners.delete(listener);
          },
        };
      };
      fire(data?: T) {
        for (const listener of [...this.listeners]) {
          listener(data as T);
        }
      }
      dispose() {
        this.listeners.clear();
      }
    },
    TreeItem: class {
      description?: string;
      tooltip?: string;
      iconPath?: any;
      command?: any;
      constructor(
        public label: string,
        public collapsibleState?: number
      ) {}
    },
    TreeItemCollapsibleState: {
      None: 0,
      Collapsed: 1,
      Expanded: 2,
    },
    ThemeIcon: class {
      constructor(
        public id: string,
        public color?: any
      ) {}
    },
    ThemeColor: class {
      constructor(public id: string) {}
    },
    ViewColumn: {
      One: 1,
      Two: 2,
    },
    StatusBarAlignment: {
      Left: 1,
      Right: 2,
    },
    ProgressLocation: {
      Window: 10,
      Notification: 15,
    },
    TextEditorRevealType: {
      InCenter: 2,
    },
    CodeActionKind: {
      QuickFix: { value: "quickfix" },
    },
    Range: class {
      constructor(
        public startLine: number,
        public startChar: number,
        public endLine: number,
        public endChar: number
      ) {}
    },
    Position: class {
      constructor(
        public line: number,
        public character: number
      ) {}
    },
    Selection: class {
      constructor(
        public anchor: any,
        public active: any
      ) {}
      get isEmpty() {
        return true;
      }
    },
    CodeLens: class {
      command?: any;
      constructor(
        public range: any,
        command?: any
      ) {
        this.command = command;
      }
    },
    Diagnostic: class {
      source?: string;
      code?: string;
      constructor(
        public range: any,
        public message: string,
        public severity: number
      ) {}
    },
    DiagnosticSeverity: {
      Error: 0,
      Warning: 1,
      Information: 2,
      Hint: 3,
    },
    Uri: {
      file: (path: string) => ({ fsPath: path, scheme: "file", toString: () => path }),
      parse: (str: string) => ({ fsPath: str, scheme: "file", toString: () => str }),
      joinPath: (base: { fsPath: string }, ...parts: string[]) => {
        const normalized = [base.fsPath, ...parts].join("/").replace(/\\/g, "/");
        return {
          fsPath: normalized,
          scheme: "file",
          toString: () => normalized,
        };
      },
    },
    commands: {
      executeCommand: async (command: string, ...args: unknown[]) => {
        vscodeTestState.executedCommands.push({ command, args });
        const handler = vscodeTestState.registeredCommands.get(command);
        if (handler) {
          return handler(...args);
        }
        return undefined;
      },
      registerCommand: (command: string, callback: (...args: unknown[]) => unknown) => {
        vscodeTestState.registeredCommands.set(command, callback);
        return {
          dispose: () => {
            vscodeTestState.registeredCommands.delete(command);
          },
        };
      },
    },
    env: {
      openExternal: async () => true,
    },
    workspace: {
      isTrusted: false,
      getConfiguration: () => ({
        get: (_key: string, defVal: any) => defVal,
      }),
      onDidSaveTextDocument: () => ({ dispose: () => {} }),
      onDidGrantWorkspaceTrust: () => ({ dispose: () => {} }),
      onDidChangeConfiguration: () => ({ dispose: () => {} }),
      asRelativePath: (uri: { fsPath?: string } | string) =>
        typeof uri === "string" ? uri : (uri.fsPath ?? ""),
      workspaceFolders: [],
    },
    languages: {
      createDiagnosticCollection: () => ({
        set: () => {},
        delete: () => {},
        clear: () => {},
        dispose: () => {},
      }),
      registerCodeLensProvider: () => ({ dispose: () => {} }),
      registerCodeActionsProvider: () => ({ dispose: () => {} }),
    },
    window: {
      onDidChangeActiveTextEditor: () => ({ dispose: () => {} }),
      activeTextEditor: undefined,
      registerTreeDataProvider: () => ({ dispose: () => {} }),
      registerWebviewViewProvider: () => ({ dispose: () => {} }),
      createOutputChannel: (name: string) => {
        const channel = {
          name,
          lines: [] as string[],
          shown: false,
          disposed: false,
          append: (value: string) => {
            channel.lines.push(value);
          },
          appendLine: (value: string) => {
            channel.lines.push(`${value}\n`);
          },
          show: () => {
            channel.shown = true;
          },
          dispose: () => {
            channel.disposed = true;
          },
        };
        vscodeTestState.outputChannels.push(channel);
        return channel;
      },
      createStatusBarItem: () => {
        const item = {
          text: "",
          tooltip: "",
          command: undefined as string | undefined,
          shown: false,
          show: () => {
            item.shown = true;
          },
          dispose: () => {},
        };
        vscodeTestState.statusBarItems.push(item);
        return item;
      },
      createWebviewPanel: (viewType: string, title: string, _column: number, options: unknown) => {
        const messageListeners = new Set<(msg: any) => void>();
        const disposeListeners = new Set<() => void>();
        const panel = {
          viewType,
          title,
          options,
          iconPath: undefined as unknown,
          revealed: false,
          disposed: false,
          webview: {
            html: "",
            options: {},
            onDidReceiveMessage: (cb: (msg: any) => void) => {
              messageListeners.add(cb);
              return {
                dispose: () => {
                  messageListeners.delete(cb);
                },
              };
            },
            postMessage: async () => true,
            fireMessage: (msg: any) => {
              for (const cb of [...messageListeners]) {
                cb(msg);
              }
            },
          },
          reveal: () => {
            panel.revealed = true;
          },
          onDidDispose: (cb: () => void) => {
            disposeListeners.add(cb);
            return {
              dispose: () => {
                disposeListeners.delete(cb);
              },
            };
          },
          dispose: () => {
            if (panel.disposed) return;
            panel.disposed = true;
            for (const cb of [...disposeListeners]) {
              cb();
            }
          },
        };
        vscodeTestState.createdPanels.push(panel);
        return panel;
      },
      showWarningMessage: async (message: string, ...items: string[]) => {
        vscodeTestState.warningMessages.push({ message, items });
        return vscodeTestState.warningResponse;
      },
      showInformationMessage: async () => undefined,
      withProgress: async (_options: unknown, task: () => Promise<unknown>) => task(),
    },
  };
});
