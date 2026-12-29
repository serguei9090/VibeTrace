import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const finding = (filePath: string) => ({
  id: "SEC-CWE-78-abc",
  rule_id: "py:CWE-78",
  cwe_id: "CWE-78",
  category: "taint_reachability",
  severity: "CRITICAL",
  title: "OS Command Injection",
  message: "Direct os.system call.",
  file_path: filePath,
  start_line: 1,
  end_line: 100000,
  code_hash: "deadbeef",
  non_compliant_snippet: "os.system(x)",
  compliant_snippet: "subprocess.run([x])",
  remediation_guidance: "Avoid the shell.",
  status: "UNAPPROVED",
  metadata: {
    taint_path: ["handler", "sink"],
    tainted_variables: { handler: ["cmd", "user_input"] },
  },
});

test.describe("Security audit card", () => {
  test("shows taint path, copies fix prompt, and approves an exception via inline composer", async ({
    page,
  }) => {
    let approvePayload: Record<string, unknown> | null = null;

    await page.route("**/api/security/audit**", async (route) => {
      const filePath =
        new URL(route.request().url()).searchParams.get("file_path") ??
        "src/vibetrace/indexer/main.py";
      await route.fulfill({
        json: {
          total_findings: 1,
          critical_count: 1,
          high_count: 0,
          medium_count: 0,
          low_count: 0,
          unapproved_count: 1,
          modified_count: 0,
          approved_count: 0,
          findings: [finding(filePath)],
        },
      });
    });
    await page.route("**/api/security/approve", async (route) => {
      approvePayload = route.request().postDataJSON();
      await route.fulfill({ json: { ok: true } });
    });

    let traceUrl = "";
    await page.route("**/trace?**", async (route) => {
      traceUrl = route.request().url();
      await route.fulfill({ json: { found: false, node_ids: [], hops: [], paths: [] } });
    });

    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const node = page.locator(".vibe-node").filter({ hasText: "reindex_all" }).first();
    await expect(node).toBeVisible({ timeout: 15000 });
    await expect(node).toContainText("🛡️ CRITICAL");
    await node.click();

    const auditsTab = page.getByRole("tab", { name: /Audits/i });
    await expect(auditsTab).toBeVisible({ timeout: 10000 });
    await auditsTab.click();

    const row = page.getByRole("button", { name: /CWE-78/ });
    await expect(row).toBeVisible({ timeout: 10000 });
    await row.click();

    await expect(page.getByText("Reachable from untrusted input: handler → sink")).toBeVisible();
    await expect(page.getByText(/Untrusted data variables:/)).toBeVisible();
    await expect(page.getByText(/handler\(cmd, user_input\)/)).toBeVisible();

    const showPathBtn = page.getByRole("button", { name: "Show path" });
    await expect(showPathBtn).toHaveClass(/vibe-btn/);
    await showPathBtn.click();
    await expect.poll(() => traceUrl).toContain("from_symbol=handler");
    expect(traceUrl).toContain("to_symbol=sink");

    const copyBtn = page.getByRole("button", { name: /Copy AI fix prompt/ });
    await expect(copyBtn).toHaveClass(/vibe-btn/);
    await copyBtn.click();
    const clip = await page.evaluate(() => navigator.clipboard.readText());
    expect(clip).toContain("CWE-78");

    // Two-step inline approval composer
    const approveTrigger = page.getByRole("button", { name: "Approve Exception" });
    await expect(approveTrigger).toHaveClass(/vibe-btn/);
    await approveTrigger.click();
    expect(approvePayload).toBeNull();

    // Empty rationale is blocked with inline validation feedback
    await page.getByRole("button", { name: "Confirm Approval" }).click();
    await expect(
      page.getByRole("alert").filter({ hasText: "Please enter an approval rationale" })
    ).toBeVisible();
    expect(approvePayload).toBeNull();

    const tagSelect = page.getByLabel("Disposition tag");
    await expect(tagSelect).toHaveClass(/vibe-select/);
    await tagSelect.selectOption("no-alternative");

    const rationaleInput = page.getByLabel("Approval rationale");
    await expect(rationaleInput).toHaveClass(/vibe-input/);
    await rationaleInput.fill("Validated by upstream sanitizer");

    await page.getByRole("button", { name: "Confirm Approval" }).click();
    await expect.poll(() => approvePayload?.finding_id).toBe("SEC-CWE-78-abc");
    expect(approvePayload?.tag).toBe("no-alternative");
    expect(approvePayload?.rationale).toBe("Validated by upstream sanitizer");
    await expect(
      page.getByText("Approved [no-alternative]: Validated by upstream sanitizer")
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve Exception" })).toHaveCount(0);
  });

  test("opens Unified AI Quality Gate Dashboard workspace from header", async ({ page }) => {
    await page.route("**/api/review**", async (route) => {
      await route.fulfill({
        json: {
          passed: true,
          scope: "full",
          changed_files: ["src/vibetrace/indexer/main.py"],
          unapproved_security_count: 0,
          modified_security_count: 0,
          new_splits_count: 0,
          modified_splits_count: 0,
          modified_symbols_with_callers: 0,
          coverage_gate: {
            passed: true,
            enforced: false,
            threshold_pct: 80.0,
            ast_symbol_coverage_pct: 92.5,
            effective_coverage_pct: 92.5,
            total_target_symbols: 40,
            tested_symbols_count: 37,
            coverage_source: "ast_call_graph",
            untested_symbols: [
              {
                symbol: "reindex_all",
                file_path: "src/vibetrace/indexer/main.py",
                start_line: 42,
              },
            ],
          },
          security_findings: [],
          actionable_splits: [],
          actions_required: [],
        },
      });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const gateTab = page.getByRole("tab", { name: "Quality Gate" });
    await expect(gateTab).toBeVisible({ timeout: 15000 });
    await gateTab.click();

    await expect(page.getByRole("heading", { name: "Unified AI Quality Gate" })).toBeVisible();
    await expect(page.getByText("92.5%")).toBeVisible();
    await expect(page.getByText("Call-graph analysis")).toBeVisible();
  });

  test("expands inline approval composers on Quality Gate Security and Splits tabs with full disposition list and user rationale", async ({
    page,
  }) => {
    let securityPayload: Record<string, unknown> | null = null;
    let splitPayload: Record<string, unknown> | null = null;
    let securityApproved = false;
    let splitApproved = false;

    await page.route("**/api/review**", async (route) => {
      await route.fulfill({
        json: {
          passed: securityApproved && splitApproved,
          scope: "changed",
          changed_files: ["src/api/orders.py"],
          unapproved_security_count: securityApproved ? 0 : 1,
          modified_security_count: 0,
          total_security_count: 2,
          new_splits_count: splitApproved ? 0 : 1,
          modified_splits_count: 0,
          total_splits_count: 1,
          approved_splits_count: splitApproved ? 1 : 0,
          modified_symbols_with_callers: 1,
          coverage_gate: {
            passed: true,
            enforced: false,
            threshold_pct: 80.0,
            ast_symbol_coverage_pct: 100,
            effective_coverage_pct: 100,
            total_target_symbols: 10,
            tested_symbols_count: 10,
            coverage_source: "ast_call_graph",
            untested_symbols: [],
          },
          all_splits: [
            {
              node_id: "node-dispatch",
              symbol: "dispatch_order",
              qualified_name: "orders.dispatch_order",
              file_path: "src/api/orders.py",
              start_line: 10,
              end_line: 60,
              code_hash: "abcdef1234567890",
              branches_count: 3,
              branches: ["handle_a", "handle_b", "handle_c"],
              status: splitApproved ? "APPROVED" : "NEW_UNAPPROVED",
              rationale: splitApproved ? String(splitPayload?.rationale ?? "") : null,
            },
          ],
          all_security_findings: [
            {
              id: "SEC-CWE-89-1",
              rule_id: "py:CWE-89",
              cwe_id: "CWE-89",
              category: "taint_reachability",
              severity: "HIGH",
              title: "SQL Injection via unparameterized query",
              message: "User input reaches execute().",
              file_path: "src/api/orders.py",
              start_line: 142,
              end_line: 148,
              code_hash: "deadbeef1234",
              status: securityApproved ? "APPROVED" : "UNAPPROVED",
              tag: securityApproved ? String(securityPayload?.tag ?? "") : null,
              rationale: securityApproved ? String(securityPayload?.rationale ?? "") : null,
              symbol_name: "dispatch_order",
            },
            {
              id: "SEC-CWE-209-2",
              rule_id: "py:CWE-209",
              cwe_id: "CWE-209",
              category: "ast_pattern",
              severity: "LOW",
              title: "Stack trace exposed in error handler",
              message: "Traceback returned in JSON response.",
              file_path: "src/api/errors.py",
              start_line: 31,
              end_line: 35,
              code_hash: "cafebabe5678",
              status: "APPROVED",
              tag: "compensating-control",
              rationale: "Sanitized by global API gateway response filter.",
            },
          ],
          security_findings: [],
          actionable_splits: [],
          actions_required: [],
        },
      });
    });

    await page.route("**/api/security/approve", async (route) => {
      securityPayload = route.request().postDataJSON();
      securityApproved = true;
      await route.fulfill({ json: { ok: true } });
    });

    await page.route("**/api/splits/approve", async (route) => {
      splitPayload = route.request().postDataJSON();
      splitApproved = true;
      await route.fulfill({ json: { ok: true } });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(page.getByRole("heading", { name: "Unified AI Quality Gate" })).toBeVisible();

    // Security tab: Approve Exception expands inline composer instead of immediately posting
    await page.getByRole("tab", { name: /Security, IaC & Secrets/i }).click();
    await expect(page.getByText("Approved [compensating-control]")).toBeVisible();

    await page.getByRole("button", { name: "Approve Exception" }).click();
    expect(securityPayload).toBeNull();

    const dispositionSelect = page.getByLabel("Disposition tag");
    await expect(dispositionSelect.locator("option")).toHaveText([
      "risk-accepted",
      "no-alternative",
      "false-positive",
      "compensating-control",
    ]);

    // Check WCAG 2.2 AA accessibility with inline composer expanded
    const axeResults = await new AxeBuilder({ page })
      .include("main")
      .withTags(["wcag2a", "wcag2aa", "wcag22aa"])
      .analyze();
    expect(axeResults.violations).toEqual([]);

    await dispositionSelect.selectOption("compensating-control");
    await page
      .getByLabel("Approval rationale")
      .fill("Parameterized in upstream validator middleware");
    await page.getByRole("button", { name: "Confirm Approval" }).click();

    await expect.poll(() => securityPayload?.finding_id).toBe("SEC-CWE-89-1");
    expect(securityPayload?.tag).toBe("compensating-control");
    expect(securityPayload?.rationale).toBe("Parameterized in upstream validator middleware");

    // Splits tab: Approve Baseline expands inline composer instead of immediately posting
    await page.getByRole("tab", { name: /Architectural Splits/i }).click();
    await page.getByRole("button", { name: "Approve Baseline" }).click();
    expect(splitPayload).toBeNull();

    await expect(page.getByText("Approve SHA-256 baseline")).toBeVisible();
    await page
      .getByLabel("Approval rationale")
      .fill("Reviewed 3 dispatch routes in architecture review");
    await page.getByRole("button", { name: "Confirm Baseline" }).click();

    await expect.poll(() => splitPayload?.symbol).toBe("dispatch_order");
    expect(splitPayload?.rationale).toBe("Reviewed 3 dispatch routes in architecture review");
  });
});
