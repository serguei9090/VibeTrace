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
  {
    id: "node-service",
    name: "GraphService",
    qualified_name: "core.GraphService",
    kind: "class",
    file_path: "src/vibetrace/service.py",
    start_line: 5,
    end_line: 80,
    docstring: "Manages graph queries.",
  },
];

const mockEdges = [
  {
    from_node_id: "node-endpoint",
    to_node_id: "node-app",
    relation_type: "routes",
    call_line: 22,
  },
  {
    from_node_id: "node-app",
    to_node_id: "node-service",
    relation_type: "calls",
    call_line: 55,
  },
];

async function mockMapRoomApis(page: Page) {
  await page.route("**/api/graph**", async (route) => {
    await route.fulfill({
      json: {
        nodes: mockNodes,
        edges: mockEdges,
        total_nodes: mockNodes.length,
        total_edges: mockEdges.length,
        root_node_ids: mockNodes.map((n) => n.id),
      },
    });
  });

  await page.route("**/api/search**", async (route) => {
    const query = (new URL(route.request().url()).searchParams.get("q") ?? "").toLowerCase();
    const matches = mockNodes.filter(
      (n) => n.name.toLowerCase().includes(query) || n.qualified_name.toLowerCase().includes(query)
    );
    await route.fulfill({ json: matches });
  });

  await page.route("**/api/project**", async (route) => {
    await route.fulfill({
      json: {
        project_name: "sample_project",
        is_federated: false,
        member_count: 1,
        storage: "sqlite",
        cross_repo_link_count: 0,
        members: [{ name: "sample_project", exists: true, node_count: mockNodes.length }],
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

  await page.route("**/api/source**", async (route) => {
    await route.fulfill({
      json: {
        file_path: "src/vibetrace/service.py",
        start_line: 5,
        end_line: 10,
        source_code: "5: class GraphService:\n6:     pass",
      },
    });
  });

  await page.route("**/api/splits**", async (route) => {
    await route.fulfill({ json: { splits: [] } });
  });

  await page.route("**/api/quality/audit**", async (route) => {
    await route.fulfill({
      json: {
        total_functions_audited: 1,
        findings: [],
        complexities: [],
      },
    });
  });

  await page.route("**/api/vibe/guard**", async (route) => {
    await route.fulfill({
      json: {
        found: true,
        symbol: "GraphService",
        total_callers: 1,
        callers: [],
        safety_advisory: "Caution",
      },
    });
  });
}

test.describe("Unified Map Room search, active filter summary, and layout mode controls", () => {
  test("unifies header search and symbol-kind filters across canvas and TreeSidebar, removes duplicate controls, and surfaces active filter chips & badge", async ({
    page,
  }) => {
    await mockMapRoomApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await expect(page.locator(".vibe-node")).toHaveCount(3, { timeout: 10000 });

    // Open TreeSidebar and verify no duplicate search input, kind chips, or Reset to Roots button
    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    await expect(sidebar).toBeVisible();
    await expect(sidebar.getByPlaceholder("Filter files or symbols...")).toHaveCount(0);
    await expect(sidebar.getByRole("button", { name: "Reset to Roots" })).toHaveCount(0);
    await expect(sidebar.getByTestId("tree-sidebar-filter-indicator")).toContainText(
      "Header search & Layout Filters apply here"
    );

    // Typing in MapHeader Search symbols... filters both TreeSidebar and canvas highlights
    const headerSearch = page.getByLabel("Search symbols");
    await headerSearch.fill("GraphService");
    await expect(sidebar.locator(".tree-symbol-row")).toHaveCount(1);
    await expect(sidebar.locator(".tree-symbol-row")).toContainText("GraphService");
    await expect(sidebar.getByTestId("tree-sidebar-filter-indicator")).toContainText(
      "GraphService"
    );
    await page.getByRole("button", { name: "Clear symbol search" }).click();
    await expect(sidebar.locator(".tree-symbol-row")).toHaveCount(3);

    // Only one root reset button exists in Explorer mode (Roots in MapHeader Tools popover)
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await expect(page.getByRole("button", { name: "Roots", exact: true })).toHaveCount(1);
    await page.keyboard.press("Escape");

    // Expand FilterPanel and verify Deep Impact Mode checkbox is removed
    const filterTrigger = page.getByRole("button", { name: /Layout & Filters/i });
    await expect(page.getByTestId("filter-count-badge")).toHaveCount(0);
    await filterTrigger.click();
    const filterBody = page.locator(".filter-panel-body");
    await expect(filterBody).toBeVisible();
    await expect(filterBody.getByText("Deep Impact Mode")).toHaveCount(0);
    await expect(filterBody.getByLabel("Show Private")).toBeVisible();

    // Narrow Symbols to Function + Endpoint (2/10) by unchecking the other 8 kinds
    for (const label of [
      "class",
      "interface",
      "struct",
      "trait",
      "impl",
      "enum",
      "variable",
      "module",
    ]) {
      await filterBody.getByLabel(label, { exact: true }).uncheck();
    }

    await expect(filterBody).toContainText("Symbols (2/10)");
    await expect(filterBody).toContainText("Connections (5/5)");

    // Both canvas and TreeSidebar reflect narrowed symbol kinds (App + get_graph; GraphService hidden)
    await expect(page.locator(".vibe-node")).toHaveCount(2);
    await expect(sidebar.locator(".tree-symbol-row")).toHaveCount(2);
    await expect(sidebar.getByTestId("tree-sidebar-filter-indicator")).toContainText("2/10 kinds");

    // Active-filter chips and Reset filters appear beside/above Controls
    const activeSummary = page.getByRole("region", { name: "Active filters" });
    await expect(activeSummary).toBeVisible();
    await expect(activeSummary).toContainText("Functions");
    await expect(activeSummary).toContainText("Endpoints");
    await expect(activeSummary.getByRole("button", { name: "Reset filters" })).toBeVisible();

    // Capture expanded screenshot for PR review
    await page.screenshot({ path: "/tmp/vibetrace-unified-filters-expanded.png" });

    // Collapse FilterPanel -> active-filter count badge "2" and chips remain visible
    await filterBody.getByRole("button", { name: "Hide" }).click();
    await expect(filterBody).toBeHidden();
    await expect(page.getByTestId("filter-count-badge")).toHaveText("2");
    await expect(activeSummary).toBeVisible();

    // Capture collapsed screenshot for PR review
    await page.screenshot({ path: "/tmp/vibetrace-unified-filters-collapsed.png" });

    // Dismissing Functions chip leaves only Endpoints (1/10) and updates badge to "1"
    await activeSummary.getByRole("button", { name: "Remove Functions filter" }).click();
    await expect(page.getByTestId("filter-count-badge")).toHaveText("1");
    await expect(page.locator(".vibe-node")).toHaveCount(1);
    await expect(sidebar.locator(".tree-symbol-row")).toHaveCount(1);

    // Clicking Reset filters restores all 10 symbol kinds and hides badge/summary
    await activeSummary.getByRole("button", { name: "Reset filters" }).click();
    await expect(page.getByTestId("filter-count-badge")).toHaveCount(0);
    await expect(activeSummary).toHaveCount(0);
    await expect(page.locator(".vibe-node")).toHaveCount(3);
    await expect(sidebar.locator(".tree-symbol-row")).toHaveCount(3);

    // Test Select All and Reset buttons inside Symbols & Connections sections
    await filterTrigger.click();
    await filterBody.getByLabel("class", { exact: true }).uncheck();
    await expect(filterBody).toContainText("Symbols (9/10)");
    await filterBody.getByRole("button", { name: "Select all symbol kinds" }).click();
    await expect(filterBody).toContainText("Symbols (10/10)");

    await filterBody.getByLabel("Calls", { exact: true }).uncheck();
    await expect(filterBody).toContainText("Connections (4/5)");
    await filterBody.getByRole("button", { name: "Reset connection types" }).click();
    await expect(filterBody).toContainText("Connections (5/5)");

    // Close sidebar and collapse FilterPanel before selecting GraphService on canvas
    await sidebar.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();
    await filterBody.getByRole("button", { name: "Hide" }).click();
    await expect(filterBody).toBeHidden();
    await page.getByRole("button", { name: "Fit View" }).click();

    // Select a node with upstream caller (node-service called by node-app)
    const serviceNode = page.locator(".vibe-node", { hasText: "GraphService" });
    await serviceNode.click();

    // Reopen FilterPanel and test Blast Radius impact mode transitions
    await filterTrigger.click();
    await expect(filterBody).toBeVisible();

    // Switching to Blast Radius activates impact highlighting
    await filterBody.getByRole("button", { name: "Blast Radius" }).click();
    await expect(filterBody.getByRole("button", { name: "Blast Radius" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    await expect(page.locator(".vibe-badge-impacted").first()).toBeVisible();

    // Switching back to Architecture Map immediately disables impact highlighting
    await filterBody.getByRole("button", { name: "Architecture Map" }).click();
    await expect(filterBody.getByRole("button", { name: "Architecture Map" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    await expect(page.locator(".vibe-badge-impacted")).toHaveCount(0);
  });
});
