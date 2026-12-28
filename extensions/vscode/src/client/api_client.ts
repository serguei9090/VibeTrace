export interface CallerInfo {
  caller_symbol: string;
  file_path: string;
  line: number;
  caller_type: string;
  caller_node_id?: string;
  is_cross_repo?: boolean;
  repo_name?: string;
}

export interface CallerGuardReport {
  found: boolean;
  symbol_name: string;
  qualified_name: string;
  file_path: string;
  total_callers: number;
  risk_level: "LOW" | "MEDIUM" | "HIGH";
  safety_advisory: string;
  callers: CallerInfo[];
  cross_repo_callers?: CallerInfo[];
}

export interface CalleeContract {
  name: string;
  qualified_name: string;
  file_path: string;
  call_line: number;
  signature?: string;
  docstring?: string;
}

export interface CodeSliceResult {
  found: boolean;
  name: string;
  qualified_name: string;
  file_path: string;
  start_line: number;
  end_line: number;
  source_code: string;
  callees: CalleeContract[];
}

export interface VibeBundleResult {
  target_symbol?: string;
  intent: string;
  formatted_bundle: string;
  estimated_tokens: number;
  doc_chunks?: Array<{ title: string; file_path: string; content: string }>;
  code_slice?: CodeSliceResult;
  caller_guard?: CallerGuardReport;
  test_files?: string[];
}

export interface RepoMemberStatus {
  name: string;
  path: string;
  database_path: string;
  exists: boolean;
  node_count: number;
}

export interface ProjectStatus {
  project_name: string;
  storage: string;
  manifest_path: string;
  member_count: number;
  members: RepoMemberStatus[];
  cross_repo_link_count: number;
}

export interface CrossRepoLink {
  id: string;
  client_repo: string;
  client_file: string;
  client_line: number;
  http_method: string;
  route_path: string;
  server_repo: string;
  server_file: string;
  server_line: number;
  server_handler: string;
}

export interface HealthResponse {
  status: string;
  total_nodes: number;
  total_edges: number;
}

export interface ReindexResponse {
  status: string;
  nodes_indexed?: number;
  files_indexed?: number;
}

export interface TraceHopNode {
  id: string;
  name: string;
  qualified_name: string;
  kind: string;
  file_path: string;
  start_line: number;
  end_line: number;
  signature?: string | null;
}

export interface TraceHopData {
  step_index: number;
  from_node: TraceHopNode;
  to_node: TraceHopNode;
  relation_type: string;
  call_line: number;
}

export interface SplitPointInfo {
  node_id: string;
  symbol_name: string;
  total_outgoing_branches: number;
  branch_names: string[];
}

export interface TracePathResponse {
  from_symbol: string;
  to_symbol: string;
  found: boolean;
  hops: TraceHopData[];
  paths?: TraceHopData[][];
  node_ids: string[];
  split_points?: SplitPointInfo[];
  activeRouteIndex?: number;
}

export interface SecurityFinding {
  id: string;
  rule_id: string;
  category: "taint" | "ast_rule" | "gitleaks" | "iac" | "cve";
  cwe?: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "INFO";
  title: string;
  description: string;
  file_path: string;
  line_number: number;
  code_snippet?: string;
  status: "unapproved" | "approved" | "modified";
}

export interface ArchitecturalSplit {
  symbol_name: string;
  file_path: string;
  line_number: number;
  branch_count: number;
  status: "unapproved" | "approved" | "modified";
  hash?: string;
}

export interface UnifiedReviewReport {
  scope: string;
  passed: boolean;
  changed_files: string[];
  unapproved_security_count: number;
  modified_security_count: number;
  total_security_count: number;
  new_splits_count: number;
  modified_splits_count: number;
  total_splits_count: number;
  approved_splits_count: number;
  modified_symbols_with_callers: number;
  security_findings: SecurityFinding[];
  all_security_findings: SecurityFinding[];
  actionable_splits: ArchitecturalSplit[];
  all_splits: ArchitecturalSplit[];
  caller_guards: CallerGuardReport[];
  actions_required: string[];
}

export interface BudgetedRepoMapResult {
  scope: string;
  budget_tokens: number;
  estimated_tokens: number;
  included_symbols: number;
  pruned_symbols: number;
  formatted_map: string;
}

export interface SymbolSearchResult {
  id: string;
  name: string;
  qualified_name: string;
  kind: string;
  file_path: string;
  start_line: number;
  end_line?: number;
  signature?: string | null;
}

export type ApiErrorKind = "offline" | "auth_error" | "server_error";

export interface ApiHealthResult {
  status: "online" | ApiErrorKind;
  httpStatus?: number;
  message?: string;
}

export type ApiResult<T> =
  | { ok: true; status: "online"; data: T }
  | { ok: false; status: ApiErrorKind; httpStatus?: number; message: string };

export interface GraphStats {
  nodes: number;
  edges: number;
}

export class VibeTraceApiClient {
  private baseUrl: string;
  private apiToken: string;

  constructor(baseUrl = "http://127.0.0.1:8000", apiToken = process.env.VIBETRACE_API_TOKEN ?? "") {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.apiToken = apiToken.trim();
  }

  public updateBaseUrl(baseUrl: string): void {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  public getBaseUrl(): string {
    return this.baseUrl;
  }

  public updateApiToken(token: string): void {
    this.apiToken = token.trim();
  }

  public getApiToken(): string {
    return this.apiToken;
  }

  private buildHeaders(extra?: Record<string, string>): Record<string, string> {
    const headers: Record<string, string> = { ...extra };
    if (this.apiToken) {
      headers.Authorization = `Bearer ${this.apiToken}`;
    }
    return headers;
  }

  public async getHealth(): Promise<HealthResponse | null> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/health`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(2000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as HealthResponse;
    } catch {
      return null;
    }
  }

  private classifyHttpError(resp: Response): {
    status: ApiErrorKind;
    httpStatus: number;
    message: string;
  } {
    if (resp.status === 401) {
      return {
        status: "auth_error",
        httpStatus: 401,
        message:
          "API token rejected (HTTP 401). Restart the managed daemon or check VIBETRACE_API_TOKEN.",
      };
    }
    const statusSuffix = resp.statusText ? ` (${resp.statusText})` : "";
    return {
      status: "server_error",
      httpStatus: resp.status,
      message: `VibeTrace daemon returned HTTP ${resp.status}${statusSuffix}.`,
    };
  }

  private classifyNetworkError(err: unknown): {
    status: "offline";
    message: string;
  } {
    if (err instanceof Error && err.name === "TimeoutError") {
      return {
        status: "offline",
        message: `Request to VibeTrace daemon at ${this.baseUrl} timed out.`,
      };
    }
    return {
      status: "offline",
      message: `VibeTrace daemon is unreachable at ${this.baseUrl}.`,
    };
  }

  public async checkHealth(): Promise<ApiHealthResult> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/health`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(2000),
      });
      if (resp.ok) {
        return { status: "online", httpStatus: resp.status };
      }
      return this.classifyHttpError(resp);
    } catch (err) {
      return this.classifyNetworkError(err);
    }
  }

  public async isAvailable(): Promise<boolean> {
    const health = await this.checkHealth();
    return health.status === "online";
  }

  public async getHealthResult(): Promise<ApiResult<GraphStats>> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/health`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(2000),
      });
      if (!resp.ok) {
        return { ok: false, ...this.classifyHttpError(resp) };
      }
      const data = (await resp.json()) as HealthResponse;
      return {
        ok: true,
        status: "online",
        data: {
          nodes: typeof data?.total_nodes === "number" ? data.total_nodes : 0,
          edges: typeof data?.total_edges === "number" ? data.total_edges : 0,
        },
      };
    } catch (err) {
      return { ok: false, ...this.classifyNetworkError(err) };
    }
  }

  public async getGraphStats(): Promise<ApiResult<GraphStats>> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/graph`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(2500),
      });
      if (!resp.ok) {
        return { ok: false, ...this.classifyHttpError(resp) };
      }
      const data = (await resp.json()) as { nodes?: unknown[]; edges?: unknown[] };
      return {
        ok: true,
        status: "online",
        data: {
          nodes: Array.isArray(data?.nodes) ? data.nodes.length : 0,
          edges: Array.isArray(data?.edges) ? data.edges.length : 0,
        },
      };
    } catch (err) {
      return { ok: false, ...this.classifyNetworkError(err) };
    }
  }

  public async getCallerGuard(
    symbol: string,
    filePath?: string
  ): Promise<CallerGuardReport | null> {
    try {
      const params = new URLSearchParams({ symbol });
      if (filePath) {
        params.set("file_path", filePath);
      }
      const resp = await fetch(`${this.baseUrl}/api/vibe/guard?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(4000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as CallerGuardReport;
    } catch {
      return null;
    }
  }

  public async getStagedCallerGuard(strict = false): Promise<{
    staged: boolean;
    strict: boolean;
    violation: boolean;
    reports: CallerGuardReport[];
  } | null> {
    try {
      const params = new URLSearchParams({
        staged: "true",
        strict: strict ? "true" : "false",
      });
      const resp = await fetch(`${this.baseUrl}/api/vibe/guard?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(6000),
      });
      if (!resp.ok) {
        return null;
      }
      const data = await resp.json();
      if (Array.isArray(data)) {
        return {
          staged: true,
          strict,
          violation: data.some((r: CallerGuardReport) => r.total_callers > 0),
          reports: data,
        };
      }
      return data;
    } catch {
      return null;
    }
  }

  public async getCodeSlice(
    symbol: string,
    filePath?: string,
    noCallees = false
  ): Promise<CodeSliceResult | null> {
    try {
      const params = new URLSearchParams({ symbol });
      if (filePath) {
        params.set("file_path", filePath);
      }
      if (noCallees) {
        params.set("no_callees", "true");
      }
      const resp = await fetch(`${this.baseUrl}/api/slice?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(5000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as CodeSliceResult;
    } catch {
      return null;
    }
  }

  public async getTaskBundle(
    intent: string,
    symbol?: string,
    budget = 1500
  ): Promise<VibeBundleResult | null> {
    try {
      const params = new URLSearchParams({
        intent,
        budget: String(budget),
      });
      if (symbol) {
        params.set("symbol", symbol);
      }
      const resp = await fetch(`${this.baseUrl}/api/vibe/bundle?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(8000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as VibeBundleResult;
    } catch {
      return null;
    }
  }

  public async getProjectStatus(): Promise<ProjectStatus | null> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/project`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(4000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as ProjectStatus;
    } catch {
      return null;
    }
  }

  public async getProjectLinks(): Promise<CrossRepoLink[]> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/project/links`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(5000),
      });
      if (!resp.ok) {
        return [];
      }
      const data = await resp.json();
      if (Array.isArray(data)) {
        return data as CrossRepoLink[];
      }
      return (data.links || []) as CrossRepoLink[];
    } catch {
      return [];
    }
  }

  public async reindex(filePath?: string, force = false): Promise<ReindexResponse | null> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/reindex`, {
        method: "POST",
        headers: this.buildHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ file_path: filePath, force, docs: true }),
        signal: AbortSignal.timeout(30000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as ReindexResponse;
    } catch {
      return null;
    }
  }

  public async getTrace(
    fromSymbol: string,
    toSymbol: string,
    maxDepth = 6,
    engine = "bfs"
  ): Promise<TracePathResponse | null> {
    try {
      const params = new URLSearchParams({
        from_symbol: fromSymbol,
        to_symbol: toSymbol,
        max_depth: String(maxDepth),
        engine,
        detect_splits: "true",
      });
      const resp = await fetch(`${this.baseUrl}/api/trace?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(10000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as TracePathResponse;
    } catch {
      return null;
    }
  }

  public async getReviewResult(scope = "changed"): Promise<ApiResult<UnifiedReviewReport>> {
    try {
      const params = new URLSearchParams({ scope });
      const resp = await fetch(`${this.baseUrl}/api/review?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(15000),
      });
      if (!resp.ok) {
        return { ok: false, ...this.classifyHttpError(resp) };
      }
      const data = (await resp.json()) as UnifiedReviewReport;
      return { ok: true, status: "online", data };
    } catch (err) {
      return { ok: false, ...this.classifyNetworkError(err) };
    }
  }

  public async getReview(scope = "changed"): Promise<UnifiedReviewReport | null> {
    const res = await this.getReviewResult(scope);
    return res.ok ? res.data : null;
  }

  public async getBudgetedRepoMap(
    budget = 500,
    scope = "."
  ): Promise<BudgetedRepoMapResult | null> {
    try {
      const params = new URLSearchParams({
        budget: String(budget),
        file_path: scope,
      });
      const resp = await fetch(`${this.baseUrl}/api/summary?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(10000),
      });
      if (!resp.ok) {
        return null;
      }
      return (await resp.json()) as BudgetedRepoMapResult;
    } catch {
      return null;
    }
  }

  public async approveSplit(
    symbol: string,
    filePath: string,
    rationale = "Approved in VS Code"
  ): Promise<boolean> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/splits/approve`, {
        method: "POST",
        headers: this.buildHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          symbol,
          file_path: filePath,
          status: "approved",
          rationale,
        }),
        signal: AbortSignal.timeout(5000),
      });
      return resp.ok;
    } catch {
      return false;
    }
  }

  public async searchSymbols(query: string, limit = 25): Promise<SymbolSearchResult[]> {
    try {
      const params = new URLSearchParams({
        q: query,
        limit: String(limit),
      });
      const resp = await fetch(`${this.baseUrl}/api/search?${params.toString()}`, {
        headers: this.buildHeaders(),
        signal: AbortSignal.timeout(4000),
      });
      if (!resp.ok) {
        return [];
      }
      const data = await resp.json();
      if (Array.isArray(data)) {
        return data as SymbolSearchResult[];
      }
      if (data && Array.isArray(data.code)) {
        return data.code as SymbolSearchResult[];
      }
      return [];
    } catch {
      return [];
    }
  }
}
