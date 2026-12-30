import type {
  QualityAuditReportUI,
  QualityFindingUI,
  SecurityAuditReportUI,
  SecurityFindingUI,
} from "../types";

export interface CallerSite {
  caller_name: string;
  caller_file: string;
  call_line?: number;
  call_snippet?: string;
}

export interface CallerGuardResponse {
  found: boolean;
  symbol: string;
  file_path?: string;
  total_callers: number;
  callers: CallerSite[];
  safety_advisory: string;
}

export interface BranchDetail {
  target_name: string;
  target_file: string;
  relation_type: string;
  call_line?: number | null;
}

export interface ArchitecturalSplit {
  node_id: string;
  symbol: string;
  qualified_name: string;
  file_path: string;
  start_line: number;
  end_line: number;
  code_hash: string;
  branches_count: number;
  branches: BranchDetail[];
  status: string; // APPROVED | MODIFIED_CODE | NEW_UNAPPROVED | RISK
  baseline_hash?: string | null;
  rationale?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
}

export interface SplitAuditResponse {
  total_splits: number;
  approved_count: number;
  modified_count: number;
  new_unapproved_count: number;
  splits: ArchitecturalSplit[];
}

export const DEFAULT_AUDIT_CACHE_LIMIT = 100;

export class BoundedLruCache<T> {
  private readonly entries = new Map<string, T>();
  private readonly maxEntries: number;

  constructor(maxEntries: number = DEFAULT_AUDIT_CACHE_LIMIT) {
    this.maxEntries = Math.max(1, maxEntries);
  }

  get(key: string): T | undefined {
    if (!this.entries.has(key)) return undefined;
    const value = this.entries.get(key) as T;
    this.entries.delete(key);
    this.entries.set(key, value);
    return value;
  }

  has(key: string): boolean {
    return this.entries.has(key);
  }

  set(key: string, value: T): void {
    if (this.entries.has(key)) {
      this.entries.delete(key);
    }
    this.entries.set(key, value);
    if (this.entries.size > this.maxEntries) {
      const oldestKey = this.entries.keys().next().value;
      if (oldestKey !== undefined) {
        this.entries.delete(oldestKey);
      }
    }
  }

  delete(key: string): void {
    this.entries.delete(key);
  }

  clear(): void {
    this.entries.clear();
  }

  get size(): number {
    return this.entries.size;
  }
}

const securityAuditCache = new BoundedLruCache<SecurityAuditReportUI>();
const qualityAuditCache = new BoundedLruCache<QualityAuditReportUI>();
const splitAuditCache = new BoundedLruCache<SplitAuditResponse>();
const callerGuardCache = new BoundedLruCache<CallerGuardResponse>();

export function buildFileCacheKey(apiUrl: string, filePath: string): string {
  return JSON.stringify([apiUrl, filePath]);
}

export function buildSymbolCacheKey(apiUrl: string, symbolName: string, filePath?: string): string {
  return JSON.stringify([apiUrl, symbolName, filePath ?? ""]);
}

export function getCachedSecurityAudit(
  apiUrl: string,
  filePath: string
): SecurityAuditReportUI | undefined {
  return securityAuditCache.get(buildFileCacheKey(apiUrl, filePath));
}

export function setCachedSecurityAudit(
  apiUrl: string,
  filePath: string,
  report: SecurityAuditReportUI
): void {
  securityAuditCache.set(buildFileCacheKey(apiUrl, filePath), report);
}

export function invalidateSecurityAuditCache(apiUrl: string, filePath?: string): void {
  if (!filePath) return;
  securityAuditCache.delete(buildFileCacheKey(apiUrl, filePath));
}

export function getCachedQualityAudit(
  apiUrl: string,
  filePath: string
): QualityAuditReportUI | undefined {
  return qualityAuditCache.get(buildFileCacheKey(apiUrl, filePath));
}

export function setCachedQualityAudit(
  apiUrl: string,
  filePath: string,
  report: QualityAuditReportUI
): void {
  qualityAuditCache.set(buildFileCacheKey(apiUrl, filePath), report);
}

export function invalidateQualityAuditCache(apiUrl: string, filePath?: string): void {
  if (!filePath) return;
  qualityAuditCache.delete(buildFileCacheKey(apiUrl, filePath));
}

export function getCachedSplitAudit(
  apiUrl: string,
  symbolName: string,
  filePath?: string
): SplitAuditResponse | undefined {
  return splitAuditCache.get(buildSymbolCacheKey(apiUrl, symbolName, filePath));
}

export function setCachedSplitAudit(
  apiUrl: string,
  symbolName: string,
  filePath: string | undefined,
  response: SplitAuditResponse
): void {
  splitAuditCache.set(buildSymbolCacheKey(apiUrl, symbolName, filePath), response);
}

export function invalidateSplitAuditCache(
  apiUrl: string,
  symbolName: string,
  filePath?: string
): void {
  splitAuditCache.delete(buildSymbolCacheKey(apiUrl, symbolName, filePath));
}

export function getCachedCallerGuard(
  apiUrl: string,
  symbolName: string,
  filePath?: string
): CallerGuardResponse | undefined {
  return callerGuardCache.get(buildSymbolCacheKey(apiUrl, symbolName, filePath));
}

export function setCachedCallerGuard(
  apiUrl: string,
  symbolName: string,
  filePath: string | undefined,
  response: CallerGuardResponse
): void {
  callerGuardCache.set(buildSymbolCacheKey(apiUrl, symbolName, filePath), response);
}

export function invalidateCallerGuardCache(
  apiUrl: string,
  symbolName: string,
  filePath?: string
): void {
  callerGuardCache.delete(buildSymbolCacheKey(apiUrl, symbolName, filePath));
}

export function clearInspectorAuditCaches(): void {
  securityAuditCache.clear();
  qualityAuditCache.clear();
  splitAuditCache.clear();
  callerGuardCache.clear();
}

export function findMatchingSplit(
  response: SplitAuditResponse,
  symbolName: string,
  qualifiedName?: string | null
): ArchitecturalSplit | null {
  return (
    response.splits.find(
      (s) => s.symbol === symbolName || (qualifiedName && s.qualified_name === qualifiedName)
    ) || null
  );
}

export function filterSecurityFindingsInRange(
  findings: SecurityFindingUI[],
  startLine?: number,
  endLine?: number
): SecurityFindingUI[] {
  return findings.filter(
    (f) =>
      startLine == null || endLine == null || (f.start_line <= endLine && f.end_line >= startLine)
  );
}

export function filterQualityFindingsInRange(
  findings: QualityFindingUI[],
  startLine?: number,
  endLine?: number
): QualityFindingUI[] {
  return findings.filter(
    (f) =>
      startLine == null || endLine == null || (f.start_line <= endLine && f.end_line >= startLine)
  );
}

export interface CachedAuditSummary {
  splitLoaded: boolean;
  securityLoaded: boolean;
  qualityLoaded: boolean;
  splitActiveCount: number;
  securityActiveCount: number;
  qualityActiveCount: number;
  hasSplitContent: boolean;
  hasSecurityContent: boolean;
  hasQualityContent: boolean;
}

export function getCachedAuditSummaryForSymbol(
  apiUrl: string,
  symbol: {
    name: string;
    qualified_name?: string | null;
    file_path?: string;
    start_line?: number;
    end_line?: number;
  }
): CachedAuditSummary {
  const isExternalFile = !symbol.file_path || symbol.file_path === "external";

  const cachedSplit = symbol.name
    ? getCachedSplitAudit(apiUrl, symbol.name, symbol.file_path)
    : undefined;
  const matchedSplit = cachedSplit
    ? findMatchingSplit(cachedSplit, symbol.name, symbol.qualified_name)
    : null;
  const splitLoaded = !symbol.name || cachedSplit !== undefined;
  const splitActiveCount = matchedSplit && matchedSplit.status !== "APPROVED" ? 1 : 0;
  const hasSplitContent = Boolean(matchedSplit);

  const cachedSecurity = isExternalFile
    ? undefined
    : getCachedSecurityAudit(apiUrl, symbol.file_path as string);
  const securityLoaded = isExternalFile || cachedSecurity !== undefined;
  const securityFindings = cachedSecurity
    ? filterSecurityFindingsInRange(cachedSecurity.findings, symbol.start_line, symbol.end_line)
    : [];
  const securityActiveCount = securityFindings.filter((f) => f.status !== "APPROVED").length;
  const hasSecurityContent = securityFindings.length > 0;

  const cachedQuality = isExternalFile
    ? undefined
    : getCachedQualityAudit(apiUrl, symbol.file_path as string);
  const qualityLoaded = isExternalFile || cachedQuality !== undefined;
  const qualityFindings = cachedQuality
    ? filterQualityFindingsInRange(cachedQuality.findings, symbol.start_line, symbol.end_line)
    : [];
  const qualityActiveCount = qualityFindings.filter((f) => f.status !== "APPROVED").length;
  const hasQualityContent = Boolean(cachedQuality);

  return {
    splitLoaded,
    securityLoaded,
    qualityLoaded,
    splitActiveCount,
    securityActiveCount,
    qualityActiveCount,
    hasSplitContent,
    hasSecurityContent,
    hasQualityContent,
  };
}
