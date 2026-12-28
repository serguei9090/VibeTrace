export interface SplitUI {
  node_id: string;
  symbol: string;
  qualified_name: string;
  file_path: string;
  start_line: number;
  end_line: number;
  code_hash: string;
  branches_count: number;
  branches?: string[];
  status: string;
  rationale?: string | null;
}

export type LayoutMode = "map" | "trace" | "impact";
export type ViewMode = "explorer" | "full";
export type WorkspaceMode = "map" | "dashboard" | "docs";

export const ALL_SYMBOL_KINDS = [
  "function",
  "class",
  "interface",
  "struct",
  "trait",
  "impl",
  "enum",
  "variable",
  "module",
  "endpoint",
] as const;

export const ALL_CONNECTION_TYPES = ["calls", "routes", "imports", "inherits", "defines"] as const;

export interface RawGraphNode {
  id: string;
  name: string;
  qualified_name?: string | null;
  parent_id?: string | null;
  kind: string;
  file_path: string;
  start_line: number;
  end_line: number;
  signature?: string | null;
  docstring?: string | null;
  decorators?: string | null;
  visibility?: string | null;
  unrevealed_callers?: number;
  unrevealed_callees?: number;
  total_callers?: number;
  total_callees?: number;
}

export interface RawGraphEdge {
  id?: number;
  from_node_id: string;
  to_node_id: string;
  relation_type: string;
  call_line?: number | null;
}

export interface GraphData {
  nodes: RawGraphNode[];
  edges: RawGraphEdge[];
  mode?: string;
  root_node_ids?: string[];
  total_nodes?: number;
  total_edges?: number;
}

export interface PackageSummaryNode {
  dir: string;
  short_name: string;
  file_count: number;
  symbol_count: number;
  endpoint_count: number;
  class_count: number;
  function_count: number;
  top_symbols: string[];
}

export interface PackageSummaryEdge {
  from_dir: string;
  to_dir: string;
  calls: number;
  imports: number;
  routes: number;
  other: number;
}

export interface PackageGraphResponse {
  packages: PackageSummaryNode[];
  package_edges: PackageSummaryEdge[];
  mode: "packages";
  total_nodes: number;
  total_edges: number;
}

export interface VibeNodeData extends Record<string, unknown> {
  id?: string;
  label: string;
  qualified_name?: string | null;
  kind: string;
  signature?: string | null;
  docstring?: string | null;
  file_path: string;
  start_line?: number;
  end_line?: number;
  visibility?: string | null;
  decorators?: string | null;
  isHighlighted?: boolean;
  isDimmed?: boolean;
  isImpact?: boolean;
  stepBadge?: string;
  impactBadge?: string;
  splitBadge?: string;
  splitBranches?: string[];
  securityBadge?: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  securityFindingId?: string;
  layoutMode?: LayoutMode;
  viewMode?: ViewMode;
  unrevealedCallees?: number;
  unrevealedCallers?: number;
  onSelectNode?: (id: string) => void;
  onExpandCallees?: (id: string) => void;
  onExpandCallers?: (id: string) => void;
  onCollapseNode?: (id: string) => void;
}

export interface SelectedElement {
  id: string;
  type: "node" | "edge";
}

export interface TraceHopNode {
  id: string;
  name: string;
  qualified_name: string;
  kind: string;
  file_path: string;
  start_line?: number | null;
  end_line?: number | null;
  signature?: string | null;
}

export interface TraceHopData {
  step_index: number;
  from_node: TraceHopNode;
  to_node: TraceHopNode;
  relation_type: string;
  call_line?: number | null;
}

export interface SplitPointInfo {
  node_id: string;
  symbol_name: string;
  total_outgoing_branches: number;
  branch_names: string[];
}

export interface ReachableSymbolsResponse {
  from_symbol: string;
  count: number;
  reachable_symbols: string[];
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

export interface AgentFocusEvent {
  type: "agent_focus";
  event_type: string;
  node_ids: string[];
  summary: string;
  from_symbol?: string | null;
  to_symbol?: string | null;
}

export interface SavedTrace {
  id: number;
  name: string;
  description?: string;
  from_symbol: string;
  to_symbol: string;
  max_depth: number;
  created_at?: string | null;
}

export interface NodeNeighborsResponse {
  center_node: RawGraphNode;
  nodes: RawGraphNode[];
  edges: RawGraphEdge[];
  caller_count: number;
  callee_count: number;
}

export interface SecurityFindingUI {
  id: string;
  rule_id: string;
  cwe_id: string;
  category: "ast_pattern" | "taint_reachability" | "package_cve" | "iac_misconfig" | "git_secret";
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "INFO";
  title: string;
  message: string;
  file_path: string;
  start_line: number;
  end_line: number;
  symbol_name?: string | null;
  code_hash: string;
  non_compliant_snippet?: string | null;
  compliant_snippet?: string | null;
  remediation_guidance?: string | null;
  status: "UNAPPROVED" | "APPROVED" | "MODIFIED_CODE" | "RISK";
  tag?: string | null;
  rationale?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  metadata?: { taint_path?: string[]; tainted_variables?: Record<string, string[]> } & Record<
    string,
    unknown
  >;
}

export interface SecurityAuditReportUI {
  total_findings: number;
  critical_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
  unapproved_count: number;
  modified_count: number;
  approved_count: number;
  findings: SecurityFindingUI[];
}

export interface UntestedSymbolUI {
  symbol: string;
  file_path: string;
  start_line: number;
}

export interface CoverageGateReportUI {
  threshold_pct: number;
  enforced: boolean;
  passed: boolean;
  status?: "PASSED" | "FAILED" | "ADVISORY" | "N/A" | string;
  total_target_symbols: number;
  tested_symbols_count: number;
  ast_symbol_coverage_pct: number | null;
  line_coverage_pct?: number | null;
  effective_coverage_pct: number | null;
  coverage_source: string;
  untested_symbols: UntestedSymbolUI[];
}

export interface UnifiedReviewReportUI {
  scope: "changed" | "full";
  passed: boolean;
  changed_files: string[];
  unapproved_security_count: number;
  modified_security_count: number;
  total_security_count?: number;
  new_splits_count: number;
  modified_splits_count: number;
  total_splits_count?: number;
  approved_splits_count?: number;
  modified_symbols_with_callers: number;
  coverage_gate: CoverageGateReportUI;
  security_findings: SecurityFindingUI[];
  all_security_findings?: SecurityFindingUI[];
  actionable_splits: SplitUI[];
  all_splits?: SplitUI[];
  actions_required: string[];
}

export interface ProjectMemberUI {
  name: string;
  path: string;
  database_path: string;
  exists: boolean;
  node_count?: number;
  edge_count?: number;
  is_indexed?: boolean;
}

export interface CrossRepoLinkUI {
  source_repo: string;
  source_symbol: string;
  target_repo: string;
  target_symbol: string;
  link_type: string;
}

export interface ProjectStatusUI {
  is_federated: boolean;
  project_name: string;
  storage: string;
  manifest_path?: string;
  member_count: number;
  members: ProjectMemberUI[];
  cross_repo_link_count: number;
  links?: CrossRepoLinkUI[];
}

export interface FunctionComplexityUI {
  name: string;
  start_line: number;
  end_line: number;
  cognitive_complexity: number;
  cyclomatic_complexity: number;
  code_hash: string;
  snippet?: string | null;
}

export interface QualityFindingUI {
  id: string;
  rule_id: string;
  rspec_id?: string | null;
  category: "cognitive_complexity" | "maintainability" | "code_smell" | "clean_code" | string;
  severity: "HIGH" | "MEDIUM" | "LOW" | "INFO" | string;
  title: string;
  message: string;
  file_path: string;
  start_line: number;
  end_line: number;
  symbol_name?: string | null;
  code_hash: string;
  metric_value?: number | null;
  metric_threshold?: number | null;
  non_compliant_snippet?: string | null;
  compliant_snippet?: string | null;
  remediation_guidance?: string | null;
  status: "UNAPPROVED" | "APPROVED" | "MODIFIED_CODE" | string;
  tag?: string | null;
  rationale?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
}

export interface QualityAuditReportUI {
  total_functions_audited: number;
  high_complexity_functions: number;
  total_findings: number;
  unapproved_count: number;
  modified_count: number;
  approved_count: number;
  complexities: FunctionComplexityUI[];
  findings: QualityFindingUI[];
}
