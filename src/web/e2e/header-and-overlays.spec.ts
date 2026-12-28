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
];

const mockEdges = [
  {
    from_node_id: "node-endpoint",
    to_node_id: "node-app",
    relation_type: "routes",
    call_line: 22,
  },
];

async function mockCommonApis(page: Page, options?: { failProject?: boolean }) {
  await page.route("**/api/graph**", async (route) => {
    await route.fulfill({
      json: {
        nodes: mockNodes,
        edges: mockEdges,
        total_nodes: mockNodes.length,
        total_edges: mockEdges.length,
      },
    });
  });

  await page.route("**/api/project**", async (route) => {
    if (options?.failProject) {
      await route.fulfill({ status: 503, json: { detail: "Project service offline" } });
      return;
    }
    await route.fulfill({
      json: {
        project_name: "sample_project",
        is_federated: false,
        member_count: 2,
        storage: "sqlite",
        cross_repo_link_count: 0,
        members: [
          { name: "sample_project", exists: true, node_count: 42 },
          { name: "shared_lib", exists: true, node_count: 18 },
        ],
      },
    });
  });

  await page.route("**/api/saved-traces**", async (route) => {
    await route.fulfill({ json: [] });
  });

  await page.route("**/api/review**", async (route) => {
    await route.fulfill({
      json: {
        passed: true,
        scope: "changed",
        changed_files: [],
        unapproved_security_count: 0,
        modified_security_count: 0,
        total_security_count: 0,
        new_splits_count: 0,
        modified_splits_count: 0,
        total_splits_count: 0,
        approved_splits_count: 0,
        modified_symbols_with_callers: 0,
        all_splits: [],
        all_security_findings: [],
        actions_required: [],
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

test.describe("Consolidated 60px VibeTrace header and collapsed idle overlays", () => {
  test("1280x800 Map Room fits single 60px header with zero clipping, unclipped project dropdown, and collapsed Tracepath/Legend pills", async ({
    page,
  }) => {
    await mockCommonApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const header = page.locator(".vibe-header");
    await expect(header).toBeVisible();
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 10000 });

    // 1. Single 60px header with zero horizontal overflow or clipped controls
    const headerMetrics = await header.evaluate((el) => {
      const rect = el.getBoundingClientRect();
      const buttons = Array.from(el.querySelectorAll<HTMLElement>("button, input"));
      const clipped = buttons
        .filter((b) => {
          const r = b.getBoundingClientRect();
          return r.width > 0 && (r.right > rect.right + 1 || r.left < rect.left - 1);
        })
        .map((b) => b.textContent?.trim() || b.getAttribute("aria-label") || b.tagName);
      return {
        height: rect.height,
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        clipped,
      };
    });

    expect(headerMetrics.height).toBeLessThanOrEqual(62);
    expect(headerMetrics.scrollWidth).toBeLessThanOrEqual(headerMetrics.clientWidth);
    expect(headerMetrics.clipped).toEqual([]);

    // 2. Canonical VibeTrace branding across Map Room, Quality Gate, and Docs
    await expect(header.locator("h1")).toHaveText("VibeTrace");
    await expect(header).not.toContainText("VIBEGRAPH");

    // 3. Collapsed Tracepath & Legend pills on initial load (no active trace)
    const tracepathBtn = page.getByRole("button", { name: "Tracepath" });
    const legendBtn = page.getByRole("button", { name: "Legend" });
    await expect(tracepathBtn).toBeVisible();
    await expect(tracepathBtn).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByPlaceholder("From symbol...")).toHaveCount(0);

    await expect(legendBtn).toBeVisible();
    await expect(legendBtn).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByText("Nodes:")).toHaveCount(0);

    // Capture idle 1280x800 Map Room screenshot
    await page.screenshot({ path: "/tmp/vibetrace-1280-idle.png" });

    // 4. Project workspace dropdown opens below 60px bar without vertical clipping
    const projectBtn = page.getByRole("button", { name: /sample_project/i });
    await projectBtn.click();
    const projectDropdown = page.locator(".vibe-header-project-dropdown");
    await expect(projectDropdown).toBeVisible();
    await expect(projectDropdown).toContainText("Project Workspace");
    await expect(projectDropdown).toContainText("sample_project");
    await expect(projectDropdown).toContainText("shared_lib");

    const headerBox = await header.boundingBox();
    const dropdownBox = await projectDropdown.boundingBox();
    expect(headerBox).not.toBeNull();
    expect(dropdownBox).not.toBeNull();
    expect(dropdownBox!.y).toBeGreaterThanOrEqual(headerBox!.y + headerBox!.height - 12);
    expect(dropdownBox!.height).toBeGreaterThan(60);

    await page.screenshot({ path: "/tmp/vibetrace-1280-project-dropdown.png" });
    await page.keyboard.press("Escape");
    await expect(projectDropdown).toHaveCount(0);

    // 5. Tools popover exposes secondary controls & graph stats
    const toolsBtn = page.getByRole("button", { name: "Tools", exact: true });
    await toolsBtn.click();
    const toolsPopover = page.locator(".vibe-header-tools-popover");
    await expect(toolsPopover).toBeVisible();
    await expect(toolsPopover.getByRole("button", { name: "Hierarchical Explorer" })).toBeVisible();
    await expect(toolsPopover.getByRole("button", { name: "Full Map" })).toBeVisible();
    await expect(toolsPopover.getByRole("button", { name: "Roots" })).toBeVisible();
    await expect(toolsPopover.getByRole("button", { name: "Follow AI Agent" })).toBeVisible();
    await expect(toolsPopover.getByRole("button", { name: "Fast rendering" })).toBeVisible();
    await expect(toolsPopover.locator(".vibe-stat-chip")).toBeVisible();

    await page.screenshot({ path: "/tmp/vibetrace-1280-tools-popover.png" });
    await page.keyboard.press("Escape");
    await expect(toolsPopover).toHaveCount(0);

    // 6. Tracepath & Legend pills expand on click and collapse on Escape
    await tracepathBtn.click();
    await expect(page.getByPlaceholder("From symbol...")).toBeVisible();
    await legendBtn.click();
    await expect(page.getByText("Nodes:")).toBeVisible();
    await expect(page.getByText("Lines:")).toBeVisible();

    await page.screenshot({ path: "/tmp/vibetrace-1280-overlays-expanded.png" });
    await page.keyboard.press("Escape");
    await expect(page.getByText("Nodes:")).toHaveCount(0);

    // 7. Branding stays VibeTrace in Quality Gate and Docs workspaces
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(header).toContainText("VibeTrace");
    await expect(header).not.toContainText("VIBEGRAPH");

    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(header).toContainText("VibeTrace");
    await expect(header).not.toContainText("VIBEGRAPH");
  });

  test("surfaces visible status in project menu when /api/project fails", async ({ page }) => {
    await mockCommonApis(page, { failProject: true });
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const offlineBtn = page.getByRole("button", { name: /Workspace offline/i });
    await expect(offlineBtn).toBeVisible();
    await offlineBtn.click();

    const dropdown = page.locator(".vibe-header-project-dropdown");
    await expect(dropdown).toBeVisible();
    await expect(dropdown).toContainText("Project Workspace Unavailable");
    await expect(dropdown.getByRole("button", { name: "Retry" })).toBeVisible();
  });
});
