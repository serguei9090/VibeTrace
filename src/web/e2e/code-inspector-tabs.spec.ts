import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const nodes = [
  {
    id: "node-webhook",
    name: "process_payment_webhook",
    qualified_name: "payments.process_payment_webhook",
    kind: "function",
    file_path: "src/payments/webhook.py",
    start_line: 42,
    end_line: 98,
    docstring:
      "Validates incoming Stripe webhook payloads, verifies HMAC signatures, and dispatches ledger settlement updates.",
  },
  {
    id: "node-webhook-helper",
    name: "parse_webhook_headers",
    qualified_name: "payments.parse_webhook_headers",
    kind: "function",
    file_path: "src/payments/webhook.py",
    start_line: 10,
    end_line: 35,
    docstring: "Parses Stripe signature headers from incoming webhook requests.",
  },
  {
    id: "node-clean",
    name: "verify_signature",
    qualified_name: "payments.verify_signature",
    kind: "function",
    file_path: "src/payments/crypto.py",
    start_line: 12,
    end_line: 34,
    docstring: "Verifies HMAC signature on incoming webhook requests.",
  },
  {
    id: "node-caller-1",
    name: "handle_stripe_event",
    qualified_name: "payments.handle_stripe_event",
    kind: "endpoint",
    file_path: "src/payments/events.py",
    start_line: 18,
    end_line: 40,
  },
  {
    id: "node-callee-1",
    name: "update_ledger",
    qualified_name: "ledger.update_ledger",
    kind: "function",
    file_path: "src/ledger/store.py",
    start_line: 88,
    end_line: 142,
  },
  {
    id: "node-callee-2",
    name: "emit_receipt",
    qualified_name: "notifications.emit_receipt",
    kind: "function",
    file_path: "src/notifications/mail.py",
    start_line: 24,
    end_line: 51,
  },
];

const edges = [
  {
    from_node_id: "node-caller-1",
    to_node_id: "node-webhook",
    relation_type: "calls",
    call_line: 28,
  },
  {
    from_node_id: "node-webhook",
    to_node_id: "node-clean",
    relation_type: "calls",
    call_line: 47,
  },
  {
    from_node_id: "node-webhook",
    to_node_id: "node-callee-1",
    relation_type: "calls",
    call_line: 54,
  },
  {
    from_node_id: "node-webhook",
    to_node_id: "node-callee-2",
    relation_type: "calls",
    call_line: 56,
  },
];

const webhookSource = Array.from({ length: 32 }, (_, idx) => {
  const lineNum = 41 + idx;
  if (lineNum === 42) return "42: async def process_payment_webhook(request: Request):";
  if (lineNum === 54) return "54:     tx_result = await update_ledger(data_obj)";
  return `${lineNum}:     # webhook processing step ${idx + 1}`;
}).join("\n");

const cleanSource = [
  "12: def verify_signature(payload: bytes, signature: str) -> bool:",
  "13:     expected = compute_hmac(payload)",
  "14:     return hmac.compare_digest(expected, signature)",
].join("\n");

interface RequestCounts {
  source: number;
  neighbors: number;
  guard: number;
  splits: number;
  security: number;
  quality: number;
  securityByFile: Record<string, number>;
  qualityByFile: Record<string, number>;
  reset: () => void;
}

async function mockInspectorApis(page: Page): Promise<RequestCounts> {
  const counts: RequestCounts = {
    source: 0,
    neighbors: 0,
    guard: 0,
    splits: 0,
    security: 0,
    quality: 0,
    securityByFile: {},
    qualityByFile: {},
    reset() {
      this.source = 0;
      this.neighbors = 0;
      this.guard = 0;
      this.splits = 0;
      this.security = 0;
      this.quality = 0;
      this.securityByFile = {};
      this.qualityByFile = {};
    },
  };

  await page.route("**/api/graph**", async (route) => {
    await route.fulfill({ json: { nodes, edges } });
  });

  await page.route("**/api/project**", async (route) => {
    await route.fulfill({
      json: {
        project_name: "sample_project",
        is_federated: false,
        member_count: 1,
        storage: "sqlite",
        cross_repo_link_count: 0,
        members: [{ name: "sample_project", exists: true, node_count: nodes.length }],
      },
    });
  });

  await page.route("**/api/node/*/neighbors**", async (route) => {
    counts.neighbors += 1;
    const url = route.request().url();
    const center =
      nodes.find((n) => url.includes(n.id)) ?? (url.includes("node-clean") ? nodes[2] : nodes[0]);
    const relatedEdges = edges.filter(
      (e) => e.from_node_id === center.id || e.to_node_id === center.id
    );
    await route.fulfill({
      json: {
        center_node: center,
        nodes,
        edges: relatedEdges,
        caller_count: relatedEdges.filter((e) => e.to_node_id === center.id).length,
        callee_count: relatedEdges.filter((e) => e.from_node_id === center.id).length,
      },
    });
  });

  await page.route("**/api/source**", async (route) => {
    counts.source += 1;
    const filePath = new URL(route.request().url()).searchParams.get("file_path") ?? "";
    if (filePath.includes("crypto.py")) {
      await route.fulfill({
        json: {
          file_path: filePath,
          start_line: 12,
          end_line: 14,
          source_code: cleanSource,
        },
      });
    } else {
      await route.fulfill({
        json: {
          file_path: filePath,
          start_line: 41,
          end_line: 72,
          source_code: webhookSource,
        },
      });
    }
  });

  await page.route("**/api/vibe/guard**", async (route) => {
    counts.guard += 1;
    const symbol = new URL(route.request().url()).searchParams.get("symbol") ?? "";
    if (symbol === "verify_signature") {
      await route.fulfill({
        json: {
          found: true,
          symbol,
          total_callers: 0,
          callers: [],
          safety_advisory: "Safe to refactor (0 callers).",
        },
      });
    } else {
      await route.fulfill({
        json: {
          found: true,
          symbol,
          total_callers: 1,
          callers: [
            {
              caller_name: "handle_stripe_event",
              caller_file: "src/payments/events.py",
              call_line: 28,
              call_snippet: "await process_payment_webhook(request)",
            },
          ],
          safety_advisory: "1 upstream caller depends on this signature.",
        },
      });
    }
  });

  await page.route("**/api/splits/audit**", async (route) => {
    counts.splits += 1;
    const symbol = new URL(route.request().url()).searchParams.get("symbol") ?? "";
    if (symbol === "process_payment_webhook") {
      await route.fulfill({
        json: {
          total_splits: 1,
          approved_count: 0,
          modified_count: 0,
          new_unapproved_count: 1,
          splits: [
            {
              node_id: "node-webhook",
              symbol: "process_payment_webhook",
              qualified_name: "payments.process_payment_webhook",
              file_path: "src/payments/webhook.py",
              start_line: 42,
              end_line: 98,
              code_hash: "abcdef1234567890",
              branches_count: 3,
              branches: [
                {
                  target_name: "verify_signature",
                  target_file: "src/payments/crypto.py",
                  relation_type: "calls",
                  call_line: 47,
                },
                {
                  target_name: "update_ledger",
                  target_file: "src/ledger/store.py",
                  relation_type: "calls",
                  call_line: 54,
                },
              ],
              status: "NEW_UNAPPROVED",
            },
          ],
        },
      });
    } else {
      await route.fulfill({
        json: {
          total_splits: 0,
          approved_count: 0,
          modified_count: 0,
          new_unapproved_count: 0,
          splits: [],
        },
      });
    }
  });

  await page.route("**/api/security/audit**", async (route) => {
    counts.security += 1;
    const filePath = new URL(route.request().url()).searchParams.get("file_path") ?? "";
    counts.securityByFile[filePath] = (counts.securityByFile[filePath] ?? 0) + 1;
    if (filePath.includes("webhook.py")) {
      await route.fulfill({
        json: {
          total_findings: 1,
          critical_count: 0,
          high_count: 1,
          medium_count: 0,
          low_count: 0,
          unapproved_count: 1,
          modified_count: 0,
          approved_count: 0,
          findings: [
            {
              id: "SEC-CWE-345-1",
              rule_id: "py:CWE-345",
              cwe_id: "CWE-345",
              category: "ast_pattern",
              severity: "HIGH",
              title: "Unverified Webhook Timestamp",
              message: "Webhook payload timestamp should be checked for replay window.",
              file_path: filePath,
              start_line: 46,
              end_line: 52,
              code_hash: "beef1234",
              status: "UNAPPROVED",
            },
          ],
        },
      });
    } else {
      await route.fulfill({
        json: {
          total_findings: 0,
          critical_count: 0,
          high_count: 0,
          medium_count: 0,
          low_count: 0,
          unapproved_count: 0,
          modified_count: 0,
          approved_count: 0,
          findings: [],
        },
      });
    }
  });

  await page.route("**/api/quality/audit**", async (route) => {
    counts.quality += 1;
    const filePath = new URL(route.request().url()).searchParams.get("file_path") ?? "";
    counts.qualityByFile[filePath] = (counts.qualityByFile[filePath] ?? 0) + 1;
    if (filePath.includes("webhook.py")) {
      await route.fulfill({
        json: {
          total_functions_audited: 4,
          high_complexity_functions: 1,
          total_findings: 1,
          unapproved_count: 1,
          modified_count: 0,
          approved_count: 0,
          complexities: [
            {
              name: "process_payment_webhook",
              start_line: 42,
              end_line: 98,
              cognitive_complexity: 18,
              cyclomatic_complexity: 9,
              code_hash: "112233",
            },
          ],
          findings: [
            {
              id: "QUAL-1",
              rule_id: "py:S3776",
              category: "cognitive_complexity",
              severity: "MEDIUM",
              title: "High cognitive complexity in webhook handler",
              message: "Reduce nesting in webhook dispatch logic.",
              file_path: filePath,
              start_line: 42,
              end_line: 98,
              code_hash: "112233",
              status: "UNAPPROVED",
            },
          ],
        },
      });
    } else {
      await route.fulfill({
        json: {
          total_functions_audited: 3,
          high_complexity_functions: 0,
          total_findings: 0,
          unapproved_count: 0,
          modified_count: 0,
          approved_count: 0,
          complexities: [
            {
              name: "verify_signature",
              start_line: 12,
              end_line: 34,
              cognitive_complexity: 2,
              cyclomatic_complexity: 2,
              code_hash: "445566",
            },
          ],
          findings: [],
        },
      });
    }
  });

  return counts;
}

test.describe("CodeInspectorDrawer tabs (Code, Connections, Audits)", () => {
  test("opens on Code tab with >=60% source height, supports keyboard tab navigation, lazy-loads Connections and Audits, and hides metrics grid on clean symbols", async ({
    page,
  }, testInfo) => {
    const counts = await mockInspectorApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Open process_payment_webhook via TreeSidebar
    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    counts.reset();
    await sidebar.getByRole("button", { name: /process_payment_webhook\s+L42/i }).click();

    const dialog = page.getByRole("dialog", { name: "payments.process_payment_webhook" });
    await expect(dialog).toBeVisible();

    // Close sidebar for clean desktop 1280x800 layout check
    await page.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();

    // Verify 430px drawer width
    const drawerBox = await dialog.boundingBox();
    expect(drawerBox).not.toBeNull();
    expect(Math.round(drawerBox?.width ?? 0)).toBe(430);

    // Verify 3-tab bar: Audits badge is omitted before Audits tab is opened
    const codeTab = dialog.getByRole("tab", { name: "Code", exact: true });
    const connectionsTab = dialog.getByRole("tab", { name: /Connections\s*4/i });
    const auditsTab = dialog.getByRole("tab", { name: "Audits", exact: true });

    await expect(codeTab).toHaveAttribute("aria-selected", "true");
    await expect(connectionsTab).toHaveAttribute("aria-selected", "false");
    await expect(auditsTab).toHaveAttribute("aria-selected", "false");

    // Verify source viewer occupies >= 60% of drawer height on Code tab
    const sourceViewer = dialog.getByRole("region", { name: "Source code preview" });
    await expect(sourceViewer).toBeVisible();
    await expect(sourceViewer).toContainText("async def process_payment_webhook");
    const sourceBox = await sourceViewer.boundingBox();
    expect(sourceBox).not.toBeNull();
    expect((sourceBox?.height ?? 0) / (drawerBox?.height ?? 1)).toBeGreaterThanOrEqual(0.6);

    // Zero hidden-tab HTTP requests while on Code tab
    expect(counts.source).toBeGreaterThanOrEqual(1);
    expect(counts.neighbors).toBeGreaterThanOrEqual(1);
    expect(counts.guard).toBe(0);
    expect(counts.splits).toBe(0);
    expect(counts.security).toBe(0);
    expect(counts.quality).toBe(0);

    // Keyboard ArrowRight switches to Connections tab and triggers only CallerGuard
    await codeTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(connectionsTab).toBeFocused();
    await expect(connectionsTab).toHaveAttribute("aria-selected", "true");

    await expect(dialog.getByText(/Caller Guard: 1 Caller/i)).toBeVisible();
    await expect(dialog.getByText("Incoming Callers (1)")).toBeVisible();
    await expect(dialog.getByText("Outgoing Callees (3)")).toBeVisible();
    expect(counts.guard).toBe(1);
    expect(counts.splits).toBe(0);
    expect(counts.security).toBe(0);
    expect(counts.quality).toBe(0);

    await page.screenshot({ path: testInfo.outputPath("inspector-connections-tab.png") });

    // Click edge call-site button (L54) -> switches back to Code tab with highlighted call line and edge banner
    await dialog
      .getByRole("button", {
        name: "L54: Inspect calls edge from process_payment_webhook to update_ledger",
      })
      .click();
    await expect(codeTab).toHaveAttribute("aria-selected", "true");
    await expect(dialog).toContainText(
      "Edge: payments.process_payment_webhook → [calls] ledger.update_ledger at Line 54"
    );
    await expect(dialog.locator('[data-line-number="54"][data-highlighted="true"]')).toBeVisible();

    await page.screenshot({ path: testInfo.outputPath("inspector-code-tab.png") });

    // Keyboard End switches directly to Audits tab
    await codeTab.focus();
    await page.keyboard.press("End");
    const auditsTabLoaded = dialog.getByRole("tab", { name: /Audits\s*3/i });
    await expect(auditsTabLoaded).toBeFocused();
    await expect(auditsTabLoaded).toHaveAttribute("aria-selected", "true");

    // All three audit cards render inside scrollable Audits panel without clipping
    const splitDisclosureBtn = dialog.getByRole("button", { name: /Split: 3 Routes/i });
    await expect(splitDisclosureBtn).toBeVisible();
    await expect(dialog.getByRole("button", { name: /CWE-345/i })).toBeVisible();
    await expect(dialog.getByText("Quality & Complexity Matrix")).toBeVisible();
    await expect(dialog.getByText("Functions:")).toBeVisible();
    expect(counts.splits).toBe(1);
    expect(counts.security).toBe(1);
    expect(counts.quality).toBe(1);

    await page.screenshot({ path: testInfo.outputPath("inspector-audits-tab.png") });

    // Nested disclosure Escape closes only the disclosure, not the drawer
    await splitDisclosureBtn.click();
    await expect(splitDisclosureBtn).toHaveAttribute("aria-expanded", "true");
    await splitDisclosureBtn.focus();
    await page.keyboard.press("Escape");
    await expect(splitDisclosureBtn).toHaveAttribute("aria-expanded", "false");
    await expect(dialog).toBeVisible();

    // Check axe-core WCAG 2.2 AA compliance on Audits tab
    const auditsAxe = await new AxeBuilder({ page })
      .include(".code-inspector-drawer")
      .withTags(["wcag2a", "wcag2aa", "wcag22aa"])
      .analyze();
    expect(auditsAxe.violations).toEqual([]);

    // Switch to clean symbol verify_signature -> resets to Code tab, omits Audits badge until opened, no hidden-tab requests
    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    await sidebar.getByRole("button", { name: /verify_signature\s+L12/i }).click();
    await page.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();

    const cleanDialog = page.getByRole("dialog", { name: "payments.verify_signature" });
    await expect(cleanDialog).toBeVisible();
    await expect(cleanDialog.getByRole("tab", { name: "Code", exact: true })).toHaveAttribute(
      "aria-selected",
      "true"
    );
    await expect(cleanDialog.getByRole("tab", { name: "Audits", exact: true })).toBeVisible();
    expect(counts.guard).toBe(1);
    expect(counts.splits).toBe(1);
    expect(counts.security).toBe(1);
    expect(counts.quality).toBe(1);

    await cleanDialog.getByRole("tab", { name: "Audits", exact: true }).click();
    await expect(cleanDialog.getByRole("tab", { name: /Audits\s*0/i })).toBeVisible();
    await expect(cleanDialog.getByTestId("quality-audit-compliant-summary")).toBeVisible();
    await expect(cleanDialog.getByText("Cognitive: 2 · Low (Compliant)")).toBeVisible();
    await expect(cleanDialog.getByText("Functions:")).toHaveCount(0);
    await expect(cleanDialog.getByText("High Score:")).toHaveCount(0);

    await page.screenshot({ path: testInfo.outputPath("inspector-audits-clean-tab.png") });
  });

  test("reuses cached security and quality audit responses across symbols in the same file", async ({
    page,
  }) => {
    const counts = await mockInspectorApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Select first symbol in src/payments/webhook.py
    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    counts.reset();
    await sidebar.getByRole("button", { name: /process_payment_webhook\s+L42/i }).click();

    const firstDialog = page.getByRole("dialog", { name: "payments.process_payment_webhook" });
    await expect(firstDialog).toBeVisible();
    expect(counts.security).toBe(0);
    expect(counts.quality).toBe(0);
    expect(counts.splits).toBe(0);

    // Open Audits tab for process_payment_webhook
    await firstDialog.getByRole("tab", { name: "Audits", exact: true }).click();
    await expect(firstDialog.getByRole("tab", { name: /Audits\s*3/i })).toBeVisible();
    expect(counts.securityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.qualityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.splits).toBe(1);

    // Select second symbol in the same file (src/payments/webhook.py)
    await sidebar.getByRole("button", { name: /parse_webhook_headers\s+L10/i }).click();
    const secondDialog = page.getByRole("dialog", { name: "payments.parse_webhook_headers" });
    await expect(secondDialog).toBeVisible();
    // Still on Code tab -> no new requests yet
    expect(counts.securityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.qualityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.splits).toBe(1);

    // Open Audits tab for parse_webhook_headers -> reuses cached security & quality for webhook.py
    await secondDialog.getByRole("tab", { name: "Audits", exact: true }).click();
    await expect(secondDialog.getByRole("tab", { name: /Audits\s*0/i })).toBeVisible();
    expect(counts.securityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.qualityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.splits).toBe(2);

    // Returning to process_payment_webhook on Code tab immediately displays cached Audits 3 badge without refetching
    await sidebar.getByRole("button", { name: /process_payment_webhook\s+L42/i }).click();
    await expect(firstDialog.getByRole("tab", { name: /Audits\s*3/i })).toBeVisible();
    expect(counts.securityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.qualityByFile["src/payments/webhook.py"]).toBe(1);
    expect(counts.splits).toBe(2);
  });

  test("shows CallerGuardBadge polite loading StatusRegion on Connections tab and invalidates audit cache after approval", async ({
    page,
  }) => {
    const counts = await mockInspectorApis(page);

    let releaseGuard!: () => void;
    const guardGate = new Promise<void>((resolve) => {
      releaseGuard = resolve;
    });
    await page.route("**/api/vibe/guard**", async (route) => {
      counts.guard += 1;
      await guardGate;
      await route.fulfill({
        json: {
          found: true,
          symbol: "process_payment_webhook",
          total_callers: 1,
          callers: [
            {
              caller_name: "handle_stripe_event",
              caller_file: "src/payments/events.py",
              call_line: 28,
              call_snippet: "await process_payment_webhook(request)",
            },
          ],
          safety_advisory: "1 upstream caller depends on this signature.",
        },
      });
    });

    await page.route("**/api/security/approve", async (route) => {
      await route.fulfill({ json: { status: "ok" } });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    counts.reset();
    await sidebar.getByRole("button", { name: /process_payment_webhook\s+L42/i }).click();

    const dialog = page.getByRole("dialog", { name: "payments.process_payment_webhook" });
    await expect(dialog).toBeVisible();
    expect(counts.guard).toBe(0);

    // Activate Connections tab -> polite loading StatusRegion appears while /api/vibe/guard is in flight
    await dialog.getByRole("tab", { name: /Connections/i }).click();
    const guardLoading = dialog
      .locator('[role="status"]')
      .filter({ hasText: "Checking caller guard..." });
    await expect(guardLoading).toBeVisible();
    await expect(guardLoading).toHaveAttribute("aria-live", "polite");
    expect(counts.guard).toBe(1);

    releaseGuard();
    await expect(dialog.getByText(/Caller Guard: 1 Caller/i)).toBeVisible();

    // Open Audits tab -> approve security finding -> invalidates security file cache
    await dialog.getByRole("tab", { name: "Audits", exact: true }).click();
    await expect(dialog.getByRole("tab", { name: /Audits\s*3/i })).toBeVisible();
    expect(counts.securityByFile["src/payments/webhook.py"]).toBe(1);

    await dialog.getByRole("button", { name: /CWE-345/i }).click();
    await dialog.getByRole("button", { name: "Approve Exception" }).click();
    await dialog.getByLabel("Approval rationale").fill("Verified replay window upstream");
    await dialog.getByRole("button", { name: "Confirm Approval" }).click();
    await expect(dialog.getByRole("tab", { name: /Audits\s*2/i })).toBeVisible();

    // Switch to another symbol in the same file and open Audits -> invalidated security cache refetches
    await sidebar.getByRole("button", { name: /parse_webhook_headers\s+L10/i }).click();
    const secondDialog = page.getByRole("dialog", { name: "payments.parse_webhook_headers" });
    await secondDialog.getByRole("tab", { name: "Audits", exact: true }).click();
    await expect.poll(() => counts.securityByFile["src/payments/webhook.py"]).toBe(2);
    // Quality audit was not invalidated, so it still reuses the cached response
    expect(counts.qualityByFile["src/payments/webhook.py"]).toBe(1);
  });
});
