import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const mockNodes = [
  {
    id: "node-app",
    name: "App",
    qualified_name: "src.App",
    kind: "function",
    file_path: "src/web/src/App.tsx",
    start_line: 31,
    end_line: 120,
    docstring: "Root application component.",
  },
];

const mockPassingReport = {
  passed: true,
  scope: "changed",
  changed_files: ["src/web/src/App.tsx"],
  unapproved_security_count: 0,
  modified_security_count: 0,
  total_security_count: 0,
  new_splits_count: 0,
  modified_splits_count: 0,
  total_splits_count: 1,
  approved_splits_count: 1,
  modified_symbols_with_callers: 2,
  coverage_gate: {
    passed: true,
    enforced: true,
    status: "PASSED",
    threshold_pct: 80,
    ast_symbol_coverage_pct: 90,
    effective_coverage_pct: 90,
    total_target_symbols: 10,
    tested_symbols_count: 9,
    coverage_source: "ast_call_graph",
    untested_symbols: [
      {
        symbol: "MissingRemoteSymbol",
        file_path: "src/web/src/Remote.tsx",
        start_line: 12,
      },
    ],
  },
  all_splits: [],
  actionable_splits: [],
  all_security_findings: [],
  security_findings: [],
  actions_required: [],
};

async function mockBaseApis(page: Page) {
  await page.route("**/api/graph**", async (route) => {
    await route.fulfill({ json: { nodes: mockNodes, edges: [] } });
  });

  await page.route("**/api/project**", async (route) => {
    await route.fulfill({
      json: {
        project_name: "sample_project",
        is_federated: false,
        member_count: 1,
        storage: "sqlite",
        cross_repo_link_count: 0,
        members: [{ name: "sample_project", exists: true, node_count: 1 }],
      },
    });
  });

  await page.route("**/api/saved-traces**", async (route) => {
    await route.fulfill({ json: [] });
  });

  await page.route("**/api/splits**", async (route) => {
    await route.fulfill({ json: [] });
  });

  await page.route("**/api/security/audit**", async (route) => {
    await route.fulfill({ json: { findings: [] } });
  });
}

async function openQualityGate(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Quality Gate" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Unified AI Quality Gate" })
  ).toBeVisible();
}

test.describe("Quality Gate explicit view states", () => {
  test("initial loading state renders neutral placeholders and scanning status", async ({
    page,
  }) => {
    await mockBaseApis(page);
    let releaseReview!: () => void;
    const reviewGate = new Promise<void>((resolve) => {
      releaseReview = resolve;
    });

    await page.route("**/api/review**", async (route) => {
      await reviewGate;
      await route.fulfill({ json: mockPassingReport });
    });

    await openQualityGate(page);

    await expect(page.getByText("SCANNING", { exact: true })).toBeVisible();
    await expect(page.getByText("Running Unified AI Quality Gate scan...")).toBeVisible();
    await expect(page.getByText("0 Unapproved")).toHaveCount(0);
    await expect(page.getByText("100%")).toHaveCount(0);
    const progressBar = page.getByRole("progressbar", { name: /Test coverage gate/i });
    await expect(progressBar).toHaveAttribute("aria-valuenow", "0");

    releaseReview();
    await expect(page.getByText("PASS — READY TO COMMIT")).toBeVisible();
  });

  test("failed initial scan shows SCAN FAILED, neutral KPIs, recovery panel, and recovers on Retry Scan", async ({
    page,
  }) => {
    await mockBaseApis(page);
    let reviewCalls = 0;

    await page.route("**/api/review**", async (route) => {
      reviewCalls += 1;
      if (reviewCalls === 1) {
        await route.fulfill({
          status: 503,
          statusText: "Service Unavailable",
          json: { detail: "Backend unavailable" },
        });
        return;
      }
      await route.fulfill({ json: mockPassingReport });
    });

    await openQualityGate(page);

    await expect(page.getByText("SCAN FAILED", { exact: true })).toBeVisible();
    await expect(page.getByText("Running Unified AI Quality Gate scan...")).toHaveCount(0);
    await expect(page.getByText("0 Unapproved")).toHaveCount(0);
    await expect(page.getByText("100%")).toHaveCount(0);
    await expect(page.getByText("Unavailable", { exact: true })).toHaveCount(3);
    await expect(page.getByText("(No scan data)")).toBeVisible();

    const progressBar = page.getByRole("progressbar", { name: /Test coverage gate/i });
    await expect(progressBar).toHaveAttribute("aria-valuenow", "0");

    const errorPanel = page.getByRole("alert").filter({ hasText: "Quality Gate scan failed" });
    await expect(errorPanel).toBeVisible();
    await expect(errorPanel).toContainText(
      "Could not reach the review API (503 Service Unavailable)."
    );
    await expect(page.getByRole("button", { name: "Switch to Full Repository" })).toBeVisible();

    const axeResults = await new AxeBuilder({ page })
      .include("main")
      .withTags(["wcag2a", "wcag2aa", "wcag22aa"])
      .analyze();
    expect(axeResults.violations).toEqual([]);

    await page.getByRole("button", { name: "Retry Scan" }).click();

    await expect(page.getByText("PASS — READY TO COMMIT")).toBeVisible();
    await expect(page.getByText("90%")).toBeVisible();
    expect(reviewCalls).toBe(2);
  });

  test("failed refresh keeps previous report visible and shows assertive stale-data warning with Retry", async ({
    page,
  }) => {
    await mockBaseApis(page);
    let reviewCalls = 0;

    await page.route("**/api/review**", async (route) => {
      reviewCalls += 1;
      if (reviewCalls === 2) {
        await route.fulfill({
          status: 503,
          statusText: "Service Unavailable",
          json: { detail: "Temporary outage" },
        });
        return;
      }
      await route.fulfill({ json: mockPassingReport });
    });

    await openQualityGate(page);
    await expect(page.getByText("PASS — READY TO COMMIT")).toBeVisible();
    await expect(page.getByText("90%")).toBeVisible();

    await page.getByRole("button", { name: "Re-run Gate" }).click();

    const staleBanner = page
      .getByRole("alert")
      .filter({ hasText: "Showing previous scan results — refresh failed:" });
    await expect(staleBanner).toBeVisible();
    await expect(staleBanner).toContainText("503 Service Unavailable");
    // Previous report remains visible
    await expect(page.getByText("PASS — READY TO COMMIT")).toBeVisible();
    await expect(page.getByText("90%")).toBeVisible();

    await staleBanner.getByRole("button", { name: "Retry" }).click();
    await expect(staleBanner).toHaveCount(0);
    expect(reviewCalls).toBe(3);
  });

  test("N/A coverage renders N/A, 0 / 0 symbols in scope, and neutral empty progress bar", async ({
    page,
  }) => {
    await mockBaseApis(page);
    await page.route("**/api/review**", async (route) => {
      await route.fulfill({
        json: {
          ...mockPassingReport,
          changed_files: [],
          coverage_gate: {
            passed: true,
            enforced: true,
            status: "N/A",
            threshold_pct: 80,
            ast_symbol_coverage_pct: null,
            effective_coverage_pct: null,
            total_target_symbols: 0,
            tested_symbols_count: 0,
            coverage_source: "ast_call_graph",
            untested_symbols: [],
          },
        },
      });
    });

    await openQualityGate(page);

    await expect(page.getByText("100%")).toHaveCount(0);
    await expect(page.getByText("N/A", { exact: true })).toBeVisible();
    await expect(page.getByText("(0 / 0 symbols in scope)")).toBeVisible();
    const progressBar = page.getByRole("progressbar", { name: /Test coverage gate/i });
    await expect(progressBar).toHaveAttribute("aria-valuenow", "0");
    await expect(progressBar).toHaveAttribute("aria-valuetext", "N/A (0 / 0 symbols in scope)");
  });

  test("failed /api/search from Inspect on Map reports plain-language error in top StatusRegion", async ({
    page,
  }) => {
    await mockBaseApis(page);
    await page.route("**/api/review**", async (route) => {
      await route.fulfill({ json: mockPassingReport });
    });
    await page.route("**/api/search**", async (route) => {
      await route.fulfill({
        status: 500,
        statusText: "Internal Server Error",
        json: { detail: "Database locked" },
      });
    });

    await openQualityGate(page);
    await expect(page.getByText("MissingRemoteSymbol")).toBeVisible();

    await page.getByRole("button", { name: "Inspect on Map" }).click();

    const errorBanner = page
      .getByRole("alert")
      .filter({ hasText: 'Could not look up "MissingRemoteSymbol" on the architecture map.' });
    await expect(errorBanner).toBeVisible();
  });
});
