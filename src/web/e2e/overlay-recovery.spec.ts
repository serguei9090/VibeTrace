import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const sampleNodes = [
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
  {
    id: "node-endpoint",
    name: "get_graph",
    qualified_name: "api.get_graph",
    kind: "endpoint",
    file_path: "src/vibetrace/server_api.py",
    start_line: 10,
    end_line: 45,
    docstring: "Returns the architecture graph.",
  },
];

const sampleEdges = [
  {
    from_node_id: "node-endpoint",
    to_node_id: "node-app",
    relation_type: "routes",
    call_line: 22,
  },
];

function rectsOverlap(
  a: { x: number; y: number; width: number; height: number },
  b: { x: number; y: number; width: number; height: number }
): boolean {
  return a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;
}

async function mockAuxiliaryApis(page: Page) {
  await page.route("**/api/project**", async (route) => {
    await route.fulfill({
      json: {
        project_name: "VibeTrace",
        is_federated: false,
        member_count: 1,
        storage: "sqlite",
        cross_repo_link_count: 0,
        members: [{ name: "VibeTrace", exists: true, node_count: 2 }],
      },
    });
  });

  await page.route("**/api/saved-traces**", async (route) => {
    await route.fulfill({ json: [] });
  });

  await page.route("**/api/security/audit**", async (route) => {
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
  });

  await page.route("**/api/docs/catalogs**", async (route) => {
    await route.fulfill({ json: [] });
  });

  await page.route("**/api/docs/search**", async (route) => {
    await route.fulfill({ json: [] });
  });
}

async function expectNoContrastViolations(page: Page, label: string) {
  const results = await new AxeBuilder({ page }).withRules(["color-contrast"]).analyze();
  expect(results.violations, `${label} color-contrast violations`).toEqual([]);
}

test.describe("Dedicated overlay layer, centered recovery cards, and ErrorBoundary", () => {
  test("backend offline renders centered recovery card outside ReactFlow with zero header overlap and working Retry", async ({
    page,
  }) => {
    await mockAuxiliaryApis(page);
    let shouldFail = true;
    await page.route("**/api/graph**", async (route) => {
      if (shouldFail) {
        await route.abort("connectionrefused");
        return;
      }
      await route.fulfill({
        json: {
          nodes: sampleNodes,
          edges: sampleEdges,
          total_nodes: sampleNodes.length,
          total_edges: sampleEdges.length,
        },
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Overlay layer is mounted inside <main> as a sibling outside .react-flow
    await expect(page.locator('main [data-testid="map-room-overlay-layer"]')).toHaveCount(1);
    await expect(page.locator('.react-flow [data-testid="map-room-overlay-layer"]')).toHaveCount(0);

    const card = page.getByTestId("recovery-card-error");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Unable to connect to VibeTrace backend");

    const retryBtn = page.getByRole("button", { name: "Retry Connection" });
    await expect(retryBtn).toBeVisible();
    await expect(retryBtn).not.toBeFocused();

    // Assertive screen reader announcement
    await expect(page.locator('[data-announcer="assertive"]')).toContainText("Error:");

    // Header, controls, and legend toggle remain visible and unobstructed
    const header = page.locator(".vibe-header");
    await expect(header).toBeVisible();
    await expect(page.locator(".react-flow__controls")).toBeVisible();
    await expect(page.getByRole("button", { name: "Legend" })).toBeVisible();

    const headerBox = await header.boundingBox();
    const cardBox = await card.boundingBox();
    const retryBox = await retryBtn.boundingBox();
    expect(headerBox).not.toBeNull();
    expect(cardBox).not.toBeNull();
    expect(retryBox).not.toBeNull();
    expect(rectsOverlap(headerBox!, cardBox!)).toBe(false);
    expect(rectsOverlap(headerBox!, retryBox!)).toBe(false);

    await expectNoContrastViolations(page, "Backend Offline Recovery Card");

    await page.screenshot({ path: "/tmp/overlay-backend-offline.png" });

    // Clicking Retry restores the graph
    shouldFail = false;
    await retryBtn.click();
    await expect(card).toHaveCount(0);
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });
  });

  test("unindexed database (total_nodes === 0) shows onboarding card with indexer command and Check Again", async ({
    page,
  }) => {
    await mockAuxiliaryApis(page);
    let emptyDb = true;
    await page.route("**/api/graph**", async (route) => {
      if (emptyDb) {
        await route.fulfill({
          json: { nodes: [], edges: [], total_nodes: 0, total_edges: 0 },
        });
        return;
      }
      await route.fulfill({
        json: {
          nodes: sampleNodes,
          edges: sampleEdges,
          total_nodes: sampleNodes.length,
          total_edges: sampleEdges.length,
        },
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const card = page.getByTestId("recovery-card-empty-db");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Workspace not indexed yet");
    await expect(card).toContainText("vibetrace index");

    const checkAgainBtn = page.getByRole("button", { name: "Check Again" });
    await expect(checkAgainBtn).toBeVisible();

    await expectNoContrastViolations(page, "Empty Database Recovery Card");
    await page.screenshot({ path: "/tmp/overlay-empty-db.png" });

    emptyDb = false;
    await checkAgainBtn.click();
    await expect(card).toHaveCount(0);
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });
  });

  test("active filters hiding all symbols show Reset Filters card that restores nodes in one click", async ({
    page,
  }) => {
    await mockAuxiliaryApis(page);
    await page.route("**/api/graph**", async (route) => {
      await route.fulfill({
        json: {
          nodes: sampleNodes,
          edges: sampleEdges,
          total_nodes: sampleNodes.length,
          total_edges: sampleEdges.length,
        },
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });

    // Open FilterPanel and disable the two symbol kinds present in the graph
    await page.getByRole("button", { name: /Layout & Filters/i }).click();
    await page.getByLabel("function", { exact: true }).uncheck();
    await page.getByLabel("endpoint", { exact: true }).uncheck();

    const card = page.getByTestId("recovery-card-filter-empty");
    await expect(card).toBeVisible();
    await expect(card).toContainText("No symbols match active filters");

    await expectNoContrastViolations(page, "Filter Empty Recovery Card");
    await page.screenshot({ path: "/tmp/overlay-filter-empty.png" });

    // One click restores nodes without closing the filter panel first
    await page.getByRole("button", { name: "Reset Filters" }).click();
    await expect(card).toHaveCount(0);
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });
  });

  test("non-fatal refresh error over populated graph shows dismissible floating alert bar in top canvas lane with zero overlap at 1280x800", async ({
    page,
  }) => {
    await mockAuxiliaryApis(page);
    let failRefresh = false;
    await page.route("**/api/graph**", async (route) => {
      if (failRefresh) {
        await route.fulfill({ status: 500, json: { detail: "ELK layout sync failed" } });
        return;
      }
      await route.fulfill({
        json: {
          nodes: sampleNodes,
          edges: sampleEdges,
          total_nodes: sampleNodes.length,
          total_edges: sampleEdges.length,
        },
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });

    // Trigger refresh failure while graph nodes are visible
    failRefresh = true;
    await page.getByRole("button", { name: /Sync Graph/i }).click();

    const alertBar = page.getByTestId("floating-error-alert");
    await expect(alertBar).toBeVisible();
    await expect(page.locator(".vibe-node").first()).toBeVisible();

    const headerBox = await page.locator(".vibe-header").boundingBox();
    const traceBarBox = await page.locator(".react-flow__panel.top.left").boundingBox();
    const filterBtnBox = await page
      .getByRole("button", { name: /Layout & Filters/i })
      .boundingBox();
    const alertBox = await alertBar.boundingBox();

    expect(headerBox).not.toBeNull();
    expect(traceBarBox).not.toBeNull();
    expect(filterBtnBox).not.toBeNull();
    expect(alertBox).not.toBeNull();

    // Clears flow-positioned .vibe-header at top: 12px inside .map-room-main and does not overlap TracePathBar or Layout & Filters
    const headerBottom = headerBox!.y + headerBox!.height;
    expect(alertBox!.y).toBeGreaterThanOrEqual(headerBottom + 8);
    expect(alertBox!.y).toBeLessThanOrEqual(headerBottom + 16);
    expect(rectsOverlap(headerBox!, alertBox!)).toBe(false);
    expect(rectsOverlap(traceBarBox!, alertBox!)).toBe(false);
    expect(rectsOverlap(filterBtnBox!, alertBox!)).toBe(false);

    await expectNoContrastViolations(page, "Floating Error Alert Bar");
    await page.screenshot({ path: "/tmp/overlay-floating-alert.png" });

    // Dismiss hides the alert while keeping the graph visible
    await page.getByRole("button", { name: "Dismiss alert" }).click();
    await expect(alertBar).toHaveCount(0);
    await expect(page.locator(".vibe-node").first()).toBeVisible();
  });

  test("ErrorBoundary catches render crash inside Map Room child and recovers via Reload Map Room", async ({
    page,
  }) => {
    await mockAuxiliaryApis(page);
    let returnMalformedNode = true;
    await page.route("**/api/graph**", async (route) => {
      if (returnMalformedNode) {
        await route.fulfill({
          json: {
            nodes: [
              {
                id: "node-bad",
                name: "BrokenSymbol",
                qualified_name: "src.BrokenSymbol",
                kind: "function",
                file_path: "src/broken.ts",
                start_line: 1,
                end_line: 5,
                decorators: [{ invalid: "object-child-crash" }],
              },
            ],
            edges: [],
            total_nodes: 1,
            total_edges: 0,
          },
        });
        return;
      }
      await route.fulfill({
        json: {
          nodes: sampleNodes,
          edges: sampleEdges,
          total_nodes: sampleNodes.length,
          total_edges: sampleEdges.length,
        },
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const boundary = page.locator('[data-error-boundary="map-room"]');
    await expect(boundary).toBeVisible({ timeout: 10000 });
    await expect(boundary).toContainText("Map Room encountered a render error");
    await expect(page.getByRole("button", { name: "Reload Map Room" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Reload App" })).toBeVisible();

    // Header remains intact outside the Map Room boundary
    await expect(page.locator(".vibe-header")).toBeVisible();

    await expectNoContrastViolations(page, "ErrorBoundary Recovery Card");
    await page.screenshot({ path: "/tmp/overlay-error-boundary.png" });

    // Recover by clicking Reload Map Room
    returnMalformedNode = false;
    await page.getByRole("button", { name: "Reload Map Room" }).click();
    await expect(boundary).toHaveCount(0);
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });
  });
});
