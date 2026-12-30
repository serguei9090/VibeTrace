import { beforeEach, describe, expect, test } from "bun:test";
import {
  BoundedLruCache,
  clearInspectorAuditCaches,
  getCachedAuditSummaryForSymbol,
  getCachedCallerGuard,
  getCachedQualityAudit,
  getCachedSecurityAudit,
  getCachedSplitAudit,
  invalidateCallerGuardCache,
  invalidateQualityAuditCache,
  invalidateSecurityAuditCache,
  invalidateSplitAuditCache,
  setCachedCallerGuard,
  setCachedQualityAudit,
  setCachedSecurityAudit,
  setCachedSplitAudit,
} from "../inspectorAuditCache";

describe("inspectorAuditCache", () => {
  beforeEach(() => {
    clearInspectorAuditCaches();
  });

  test("BoundedLruCache evicts least recently used entry when over capacity", () => {
    const cache = new BoundedLruCache<number>(2);
    cache.set("a", 1);
    cache.set("b", 2);
    // Access "a" so "b" becomes least recently used
    expect(cache.get("a")).toBe(1);
    cache.set("c", 3);
    expect(cache.has("b")).toBe(false);
    expect(cache.get("a")).toBe(1);
    expect(cache.get("c")).toBe(3);
    expect(cache.size).toBe(2);
  });

  test("caches and invalidates security, quality, split, and caller guard entries by key", () => {
    const api = "http://localhost:8000";

    setCachedSecurityAudit(api, "src/a.py", {
      total_findings: 1,
      critical_count: 0,
      high_count: 1,
      medium_count: 0,
      low_count: 0,
      unapproved_count: 1,
      modified_count: 0,
      approved_count: 0,
      findings: [],
    });
    expect(getCachedSecurityAudit(api, "src/a.py")?.high_count).toBe(1);
    expect(getCachedSecurityAudit(api, "src/b.py")).toBeUndefined();
    invalidateSecurityAuditCache(api, "src/a.py");
    expect(getCachedSecurityAudit(api, "src/a.py")).toBeUndefined();

    setCachedQualityAudit(api, "src/a.py", {
      total_functions_audited: 2,
      high_complexity_functions: 1,
      total_findings: 1,
      unapproved_count: 1,
      modified_count: 0,
      approved_count: 0,
      complexities: [],
      findings: [],
    });
    expect(getCachedQualityAudit(api, "src/a.py")?.total_functions_audited).toBe(2);
    invalidateQualityAuditCache(api, "src/a.py");
    expect(getCachedQualityAudit(api, "src/a.py")).toBeUndefined();

    setCachedSplitAudit(api, "fn_a", "src/a.py", {
      total_splits: 1,
      approved_count: 0,
      modified_count: 0,
      new_unapproved_count: 1,
      splits: [],
    });
    expect(getCachedSplitAudit(api, "fn_a", "src/a.py")?.total_splits).toBe(1);
    expect(getCachedSplitAudit(api, "fn_a", "src/other.py")).toBeUndefined();
    invalidateSplitAuditCache(api, "fn_a", "src/a.py");
    expect(getCachedSplitAudit(api, "fn_a", "src/a.py")).toBeUndefined();

    setCachedCallerGuard(api, "fn_a", "src/a.py", {
      found: true,
      symbol: "fn_a",
      total_callers: 2,
      callers: [],
      safety_advisory: "2 callers",
    });
    expect(getCachedCallerGuard(api, "fn_a", "src/a.py")?.total_callers).toBe(2);
    invalidateCallerGuardCache(api, "fn_a", "src/a.py");
    expect(getCachedCallerGuard(api, "fn_a", "src/a.py")).toBeUndefined();
  });

  test("getCachedAuditSummaryForSymbol computes cached counts scoped to symbol line range", () => {
    const api = "http://localhost:8000";
    const symA = {
      name: "fn_a",
      qualified_name: "mod.fn_a",
      file_path: "src/mod.py",
      start_line: 10,
      end_line: 30,
    };
    const symB = {
      name: "fn_b",
      qualified_name: "mod.fn_b",
      file_path: "src/mod.py",
      start_line: 40,
      end_line: 60,
    };

    // Before caching, all loaded flags are false
    const initial = getCachedAuditSummaryForSymbol(api, symA);
    expect(initial.splitLoaded).toBe(false);
    expect(initial.securityLoaded).toBe(false);
    expect(initial.qualityLoaded).toBe(false);

    // Populate file-level security & quality + symbol-level split for symA
    setCachedSplitAudit(api, "fn_a", "src/mod.py", {
      total_splits: 1,
      approved_count: 0,
      modified_count: 0,
      new_unapproved_count: 1,
      splits: [
        {
          node_id: "n1",
          symbol: "fn_a",
          qualified_name: "mod.fn_a",
          file_path: "src/mod.py",
          start_line: 10,
          end_line: 30,
          code_hash: "abc",
          branches_count: 2,
          branches: [],
          status: "NEW_UNAPPROVED",
        },
      ],
    });
    setCachedSecurityAudit(api, "src/mod.py", {
      total_findings: 2,
      critical_count: 0,
      high_count: 2,
      medium_count: 0,
      low_count: 0,
      unapproved_count: 2,
      modified_count: 0,
      approved_count: 0,
      findings: [
        {
          id: "SEC-1",
          rule_id: "py:CWE-78",
          cwe_id: "CWE-78",
          category: "ast_pattern",
          severity: "HIGH",
          title: "Finding in fn_a",
          message: "msg",
          file_path: "src/mod.py",
          start_line: 15,
          end_line: 16,
          code_hash: "h1",
          status: "UNAPPROVED",
        },
        {
          id: "SEC-2",
          rule_id: "py:CWE-78",
          cwe_id: "CWE-78",
          category: "ast_pattern",
          severity: "HIGH",
          title: "Finding in fn_b",
          message: "msg",
          file_path: "src/mod.py",
          start_line: 45,
          end_line: 46,
          code_hash: "h2",
          status: "UNAPPROVED",
        },
      ],
    });
    setCachedQualityAudit(api, "src/mod.py", {
      total_functions_audited: 2,
      high_complexity_functions: 1,
      total_findings: 1,
      unapproved_count: 1,
      modified_count: 0,
      approved_count: 0,
      complexities: [],
      findings: [
        {
          id: "QUAL-1",
          rule_id: "py:S3776",
          category: "complexity",
          severity: "MEDIUM",
          title: "Complex fn_a",
          message: "msg",
          file_path: "src/mod.py",
          start_line: 10,
          end_line: 30,
          code_hash: "q1",
          status: "UNAPPROVED",
        },
      ],
    });

    const summaryA = getCachedAuditSummaryForSymbol(api, symA);
    expect(summaryA.splitLoaded).toBe(true);
    expect(summaryA.securityLoaded).toBe(true);
    expect(summaryA.qualityLoaded).toBe(true);
    expect(summaryA.splitActiveCount).toBe(1);
    expect(summaryA.securityActiveCount).toBe(1);
    expect(summaryA.qualityActiveCount).toBe(1);

    // symB shares file-level security & quality caches, but split is not cached yet
    const summaryB = getCachedAuditSummaryForSymbol(api, symB);
    expect(summaryB.splitLoaded).toBe(false);
    expect(summaryB.securityLoaded).toBe(true);
    expect(summaryB.qualityLoaded).toBe(true);
    expect(summaryB.securityActiveCount).toBe(1);
    expect(summaryB.qualityActiveCount).toBe(0);
  });
});
