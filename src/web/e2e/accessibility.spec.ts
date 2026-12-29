import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page, test } from "@playwright/test";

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
    id: "node-drawer",
    name: "CodeInspectorDrawer",
    qualified_name: "src.CodeInspectorDrawer",
    kind: "function",
    file_path: "src/web/src/features/map-room/components/CodeInspectorDrawer.tsx",
    start_line: 34,
    end_line: 140,
    docstring: "Displays code details for a selected symbol.",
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
    from_node_id: "node-app",
    to_node_id: "node-drawer",
    relation_type: "calls",
    call_line: 80,
  },
  {
    from_node_id: "node-endpoint",
    to_node_id: "node-app",
    relation_type: "routes",
    call_line: 22,
  },
];

async function mockVibeTraceApis(page: Page) {
  await page.route("**/api/graph**", async (route) => {
    await route.fulfill({ json: { nodes: mockNodes, edges: mockEdges } });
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
        project_name: "VibeTrace",
        is_federated: false,
        member_count: 1,
        storage: "sqlite",
        cross_repo_link_count: 0,
        members: [{ name: "VibeTrace", exists: true, node_count: 3 }],
      },
    });
  });

  await page.route("**/api/saved-traces**", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        json: [
          {
            id: 1,
            name: "AppToDrawer",
            from_symbol: "src.App",
            to_symbol: "src.CodeInspectorDrawer",
          },
        ],
      });
    } else {
      await route.fulfill({ json: { ok: true } });
    }
  });

  await page.route("**/api/reachable**", async (route) => {
    await route.fulfill({ json: { reachable_symbols: ["src.CodeInspectorDrawer"] } });
  });

  await page.route("**/api/trace**", async (route) => {
    await route.fulfill({
      json: {
        found: true,
        from_symbol: "src.App",
        to_symbol: "src.CodeInspectorDrawer",
        node_ids: ["node-app", "node-drawer"],
        activeRouteIndex: 0,
        hops: [
          {
            step_index: 1,
            from_node: mockNodes[0],
            to_node: mockNodes[1],
            call_line: 80,
          },
        ],
        paths: [
          [
            {
              step_index: 1,
              from_node: mockNodes[0],
              to_node: mockNodes[1],
              call_line: 80,
            },
          ],
          [
            {
              step_index: 1,
              from_node: mockNodes[2],
              to_node: mockNodes[0],
              call_line: 22,
            },
            {
              step_index: 2,
              from_node: mockNodes[0],
              to_node: mockNodes[1],
              call_line: 80,
            },
          ],
        ],
        split_points: [],
      },
    });
  });

  await page.route("**/api/source**", async (route) => {
    await route.fulfill({
      json: {
        file_path: "src/web/src/App.tsx",
        start_line: 30,
        end_line: 35,
        source_code: "30: export default function App() {\n31:   return <main />;\n32: }",
      },
    });
  });

  await page.route("**/api/vibe/guard**", async (route) => {
    await route.fulfill({
      json: {
        found: true,
        symbol: "App",
        total_callers: 1,
        callers: [
          {
            caller_name: "get_graph",
            caller_file: "src/vibetrace/server_api.py",
            call_line: 22,
            call_snippet: "App()",
          },
        ],
        safety_advisory: "1 caller",
      },
    });
  });

  await page.route("**/api/splits/audit**", async (route) => {
    await route.fulfill({
      json: {
        total_splits: 1,
        approved_count: 0,
        modified_count: 0,
        new_unapproved_count: 1,
        splits: [
          {
            node_id: "node-app",
            symbol: "App",
            qualified_name: "src.App",
            file_path: "src/web/src/App.tsx",
            start_line: 31,
            end_line: 120,
            code_hash: "abcdef1234567890",
            branches_count: 2,
            branches: [
              {
                target_name: "CodeInspectorDrawer",
                target_file: "src/web/src/features/map-room/components/CodeInspectorDrawer.tsx",
                relation_type: "calls",
                call_line: 80,
              },
            ],
            status: "NEW_UNAPPROVED",
          },
        ],
      },
    });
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

  await page.route("**/api/quality/audit**", async (route) => {
    await route.fulfill({ json: { findings: [], complexities: [] } });
  });

  await page.route("**/api/review**", async (route) => {
    await route.fulfill({
      json: {
        passed: false,
        scope: "changed",
        changed_files: ["src/web/src/App.tsx"],
        unapproved_security_count: 1,
        modified_security_count: 0,
        total_security_count: 1,
        new_splits_count: 1,
        modified_splits_count: 0,
        total_splits_count: 1,
        approved_splits_count: 0,
        modified_symbols_with_callers: 1,
        coverage_gate: {
          passed: false,
          enforced: true,
          threshold_pct: 80,
          ast_symbol_coverage_pct: 72,
          effective_coverage_pct: 72,
          total_target_symbols: 25,
          tested_symbols_count: 18,
          coverage_source: "ast_call_graph",
          untested_symbols: [
            { symbol: "App", file_path: "src/web/src/App.tsx", start_line: 31 },
            {
              symbol: "CodeInspectorDrawer",
              file_path: "src/web/src/features/map-room/components/CodeInspectorDrawer.tsx",
              start_line: 34,
            },
          ],
        },
        all_splits: [
          {
            node_id: "node-app",
            symbol: "App",
            qualified_name: "src.App",
            file_path: "src/web/src/App.tsx",
            start_line: 31,
            end_line: 120,
            code_hash: "abcdef12",
            branches_count: 2,
            status: "NEW_UNAPPROVED",
          },
        ],
        all_security_findings: [
          {
            id: "SEC-1",
            rule_id: "ts:CWE-79",
            cwe_id: "CWE-79",
            category: "package_cve",
            severity: "HIGH",
            title: "Example Vulnerability",
            message: "Check input sanitization.",
            file_path: "src/web/src/App.tsx",
            start_line: 42,
            end_line: 45,
            code_hash: "deadbeef",
            status: "UNAPPROVED",
            symbol_name: "App",
          },
        ],
        actions_required: ["Add unit tests for App"],
      },
    });
  });

  await page.route("**/api/docs/catalogs**", async (route) => {
    await route.fulfill({
      json: [
        {
          name: "architecture",
          scope: "local",
          paths: ["docs/ARCHITECTURE.md"],
          doc_count: 4,
          chunk_count: 12,
        },
      ],
    });
  });

  await page.route("**/api/docs/search**", async (route) => {
    await route.fulfill({
      json: [
        {
          id: "chunk-1",
          scope: "local",
          catalog: "architecture",
          score: 0.9421,
          file_path: "docs/ARCHITECTURE.md",
          start_line: 1,
          end_line: 40,
          heading_path: "Architecture > Map Room",
          content: "VibeTrace architecture documentation. ".repeat(15),
          match_sources: ["semantic"],
        },
      ],
    });
  });
}

test.describe("Accessible UI primitives, keyboard navigation, and landmarks", () => {
  test("verifies workspace tablist keyboard nav, landmarks, and single h1 per workspace", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const mapTab = page.getByRole("tab", { name: "Map Room" });
    const gateTab = page.getByRole("tab", { name: "Quality Gate" });
    const docsTab = page.getByRole("tab", { name: "Docs" });

    // Map Room active: single main landmark, single h1, roving tabIndex, linked tabpanel
    await expect(mapTab).toHaveAttribute("aria-selected", "true");
    await expect(mapTab).toHaveAttribute("tabindex", "0");
    await expect(gateTab).toHaveAttribute("tabindex", "-1");
    await expect(docsTab).toHaveAttribute("tabindex", "-1");
    await expect(page.locator("main")).toHaveCount(1);
    await expect(page.getByRole("main", { name: "Architecture Map Room" })).toBeVisible();
    await expect(page.locator("h1")).toHaveCount(1);
    await expect(page.getByRole("tabpanel", { name: "Map Room" })).toBeVisible();

    // ArrowRight -> Quality Gate
    await mapTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(gateTab).toBeFocused();
    await expect(gateTab).toHaveAttribute("aria-selected", "true");
    await expect(gateTab).toHaveAttribute("tabindex", "0");
    await expect(page.locator("main")).toHaveCount(1);
    await expect(page.locator("h1")).toHaveCount(1);
    await expect(
      page.getByRole("heading", { level: 1, name: "Unified AI Quality Gate" })
    ).toBeVisible();
    await expect(page.getByRole("tabpanel", { name: "Quality Gate" })).toBeVisible();

    // Verify ProgressBar semantics on Test Coverage Gate
    const progressBar = page.getByRole("progressbar", { name: /Test coverage gate/i });
    await expect(progressBar).toHaveAttribute("aria-valuenow", "72");
    await expect(progressBar).toHaveAttribute("aria-valuemin", "0");
    await expect(progressBar).toHaveAttribute("aria-valuemax", "100");

    // Verify scope ToggleButtons expose aria-pressed
    const changedBtn = page.getByRole("button", { name: /Changed Code/i });
    const fullBtn = page.getByRole("button", { name: "Full Repository" });
    await expect(changedBtn).toHaveAttribute("aria-pressed", "true");
    await expect(fullBtn).toHaveAttribute("aria-pressed", "false");

    // Verify DashboardTriageTables tablist keyboard nav (ArrowRight, End, Home)
    const untestedTab = page.getByRole("tab", { name: /Untested Symbols/i });
    const splitsTab = page.getByRole("tab", { name: /Architectural Splits/i });
    const checklistTab = page.getByRole("tab", { name: /AI Remediation Checklist/i });
    await untestedTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(splitsTab).toBeFocused();
    await expect(splitsTab).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("button", { name: /Unapproved/i })).toHaveAttribute(
      "aria-pressed",
      "false"
    );

    await page.keyboard.press("End");
    await expect(checklistTab).toBeFocused();
    await expect(checklistTab).toHaveAttribute("aria-selected", "true");

    await page.keyboard.press("Home");
    await expect(untestedTab).toBeFocused();
    await expect(untestedTab).toHaveAttribute("aria-selected", "true");

    // Verify triage filter input has a programmatic label persisting after text entry
    const triageFilter = page.getByLabel("Filter symbols or files");
    await triageFilter.fill("App");
    await expect(triageFilter).toHaveValue("App");
    await expect(page.getByRole("button", { name: "Clear triage filter" })).toBeVisible();

    // End on workspace tablist -> Docs
    await gateTab.focus();
    await page.keyboard.press("End");
    await expect(docsTab).toBeFocused();
    await expect(docsTab).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("main")).toHaveCount(1);
    await expect(page.locator("h1")).toHaveCount(1);
    await expect(
      page.getByRole("heading", { level: 1, name: "Documentation Search" })
    ).toBeVisible();
    await expect(page.getByRole("tabpanel", { name: "Docs" })).toBeVisible();

    // Verify Docs search label, scope toggles, and DocChunkCard disclosure
    const docsSearch = page.getByLabel("Search documentation");
    await expect(docsSearch).toBeVisible();
    const allScopeBtn = page.getByRole("button", { name: "All", exact: true });
    await expect(allScopeBtn).toHaveAttribute("aria-pressed", "true");

    const expandChunkBtn = page.getByRole("button", { name: /Expand docs\/ARCHITECTURE\.md/i });
    await expect(expandChunkBtn).toHaveAttribute("aria-expanded", "false");
    await expandChunkBtn.click();
    const collapseChunkBtn = page.getByRole("button", { name: /Collapse docs\/ARCHITECTURE\.md/i });
    await expect(collapseChunkBtn).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(expandChunkBtn).toHaveAttribute("aria-expanded", "false");
  });

  test("verifies Map Room icon buttons, form labels, disclosures, toggles, and WebGPU keyboard nav", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // MapHeader: Search input label + clear IconButton
    const symbolSearch = page.getByLabel("Search symbols");
    await symbolSearch.fill("App");
    await expect(symbolSearch).toHaveValue("App");
    const clearSymbolSearch = page.getByRole("button", { name: "Clear symbol search" });
    await clearSymbolSearch.click();
    await expect(symbolSearch).toHaveValue("");

    // MapHeader: Project dropdown disclosure + Escape dismissal
    const projectBtn = page.getByRole("button", { name: /VibeTrace/i });
    await expect(projectBtn).toHaveAttribute("aria-expanded", "false");
    await projectBtn.click();
    await expect(projectBtn).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(projectBtn).toHaveAttribute("aria-expanded", "false");

    // MapHeader: Tools popover houses view mode toggles, Follow AI Agent, GPU Turbo
    const toolsBtn = page.getByRole("button", { name: "Tools", exact: true });
    await expect(toolsBtn).toHaveAttribute("aria-expanded", "false");
    await toolsBtn.click();
    await expect(toolsBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("button", { name: "Hierarchical Explorer" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    const followAgentBtn = page.getByRole("button", { name: "Follow AI Agent" });
    await expect(followAgentBtn).toHaveAttribute("aria-pressed", "true");
    await followAgentBtn.click();
    await expect(followAgentBtn).toHaveAttribute("aria-pressed", "false");
    await followAgentBtn.click();
    await expect(followAgentBtn).toHaveAttribute("aria-pressed", "true");
    const gpuToggle = page.getByRole("button", { name: /GPU Turbo/i });
    await expect(gpuToggle).toHaveAttribute("aria-pressed", "false");
    await page.keyboard.press("Escape");
    await expect(toolsBtn).toHaveAttribute("aria-expanded", "false");

    // TreeSidebar: Open via IconButton, verify shared-filter indicator, tree disclosures, row IconButtons
    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    const isPressed = await sidebarToggle.getAttribute("aria-pressed");
    if (isPressed !== "true") {
      await sidebarToggle.click();
    }
    await expect(page.getByRole("button", { name: "Close Hierarchy Sidebar" })).toBeVisible();
    await expect(page.getByTestId("tree-sidebar-filter-indicator")).toBeVisible();
    await expect(page.getByLabel("Filter files or symbols")).toHaveCount(0);
    await symbolSearch.fill("App");
    await expect(page.getByRole("button", { name: "Clear symbol search" })).toBeVisible();
    await page.getByRole("button", { name: "Clear symbol search" }).click();

    const hideOrShowApp = page.getByRole("button", { name: /(Hide|Show) App on canvas/i }).first();
    await expect(hideOrShowApp).toHaveAttribute("aria-pressed", /(true|false)/);
    await expect(
      page.getByRole("button", { name: "Expand connections for App" }).first()
    ).toBeVisible();
    await page.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();

    // FilterPanel: disclosure + accordion aria-expanded + layout ToggleButtons
    const filterToggle = page.getByRole("button", { name: /Layout & Filters/i });
    await expect(filterToggle).toHaveAttribute("aria-expanded", "false");
    await filterToggle.click();
    const hideFilterBtn = page.getByRole("button", { name: "Hide" });
    await expect(hideFilterBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("button", { name: "Architecture Map" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    await hideFilterBtn.click();

    // TracePathBar: collapsed pill expands on click -> labeled select, From/To inputs, Trace, Save bookmark, cancel IconButton, route toggles
    const tracepathTrigger = page.getByRole("button", { name: "Tracepath" });
    await expect(tracepathTrigger).toHaveAttribute("aria-expanded", "false");
    await tracepathTrigger.click();
    const savedSelect = page.getByLabel("Saved Architectural Traces");
    await expect(savedSelect).toBeVisible();
    await page.getByLabel("From symbol").fill("src.App");
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();

    await expect(page.getByRole("button", { name: /Route 1/i })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    await expect(page.getByRole("button", { name: /Route 2/i })).toHaveAttribute(
      "aria-pressed",
      "false"
    );
    await expect(page.getByRole("button", { name: "Clear tracepath" })).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Clear Trace (Return to Architecture Map)" })
    ).toBeVisible();

    await page.getByRole("button", { name: "Save" }).click();
    const bookmarkInput = page.getByLabel("Bookmark Name:");
    await bookmarkInput.fill("MyTrace");
    await expect(bookmarkInput).toHaveValue("MyTrace");
    await page.getByRole("button", { name: "Cancel bookmark" }).click();
    await page.getByRole("button", { name: "Clear tracepath" }).click();

    // WebGPUCanvas: Enable GPU Turbo via Tools popover, verify role="img" + aria-label, keyboard-select node -> opens CodeInspectorDrawer
    await toolsBtn.click();
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await expect(page.getByRole("button", { name: /GPU/i })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    await page.keyboard.press("Escape");
    const gpuCanvas = page.locator("canvas[role='img']");
    await expect(gpuCanvas).toHaveAttribute("aria-label", /Interactive architecture graph canvas/i);

    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("ArrowRight");
    await expect(navigatorBtn).toHaveAttribute("aria-label", /Graph symbol 2 of 3/i);
    await page.keyboard.press("Home");
    await expect(navigatorBtn).toHaveAttribute("aria-label", /Graph symbol 1 of 3: App/i);
    await page.keyboard.press("Enter");

    // CodeInspectorDrawer: named close IconButton, Connections tab CallerGuardBadge advisory, Audits tab SplitAuditCard disclosure & rationale input, Escape closes drawer
    const closeInspector = page.getByRole("button", { name: "Close code inspector" });
    await expect(closeInspector).toBeVisible();

    await page.getByRole("tab", { name: /Connections/i }).click();
    await expect(page.getByText(/Caller Guard: 1 Caller/i)).toBeVisible();
    await expect(page.getByRole("button", { name: /Caller Guard:/i })).toHaveCount(0);

    await page.getByRole("tab", { name: /Audits/i }).click();
    const splitBtn = page.getByRole("button", { name: /Split: 2 Routes/i });
    await expect(splitBtn).toHaveAttribute("aria-expanded", "false");
    await splitBtn.click();
    await expect(splitBtn).toHaveAttribute("aria-expanded", "true");

    await page.getByRole("button", { name: "Approve Split" }).click();
    const rationaleInput = page.getByLabel("Review rationale");
    await rationaleInput.fill("Verified architecture");
    await expect(rationaleInput).toHaveValue("Verified architecture");

    // Close inspector via Escape
    await closeInspector.focus();
    await page.keyboard.press("Escape");
    await expect(closeInspector).toHaveCount(0);
  });

  test("verifies TreeSidebar complementary landmark, heading linkage, and keyboard focus return", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    await expect(sidebarToggle).toHaveAttribute("aria-expanded", "false");
    await expect(sidebarToggle).not.toHaveAttribute("aria-controls");

    // Open via keyboard (Enter)
    await sidebarToggle.focus();
    await page.keyboard.press("Enter");

    await expect(sidebarToggle).toHaveAttribute("aria-expanded", "true");
    const controlsId = await sidebarToggle.getAttribute("aria-controls");
    expect(controlsId).toBeTruthy();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    await expect(sidebar).toBeVisible();
    await expect(sidebar).toHaveAttribute("id", controlsId!);

    const heading = sidebar.getByRole("heading", { level: 2, name: "Code Hierarchy" });
    await expect(heading).toBeVisible();
    const headingId = await heading.getAttribute("id");
    expect(headingId).toBeTruthy();
    await expect(sidebar).toHaveAttribute("aria-labelledby", headingId!);

    // Focus moved inside the drawer
    const isFocusInSidebar = await sidebar.evaluate(
      (el) => el === document.activeElement || el.contains(document.activeElement)
    );
    expect(isFocusInSidebar).toBe(true);

    // Dismiss via Escape -> restores focus to MapHeader toggle button
    await page.keyboard.press("Escape");
    await expect(sidebar).toHaveCount(0);
    await expect(sidebarToggle).toHaveAttribute("aria-expanded", "false");
    await expect(sidebarToggle).toBeFocused();

    // Re-open via keyboard (Space) and dismiss via close button -> restores focus to toggle button
    await page.keyboard.press("Space");
    await expect(sidebar).toBeVisible();
    await page.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();
    await expect(sidebar).toHaveCount(0);
    await expect(sidebarToggle).toBeFocused();
  });

  test("verifies CodeInspectorDrawer non-modal dialog semantics, nested disclosure Escape priority, and focus return", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Enable GPU Turbo via Tools popover to use keyboard symbol navigator trigger
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await page.keyboard.press("Escape");
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute("aria-modal", "false");

    const heading = dialog.getByRole("heading", { level: 2, name: "src.App" });
    await expect(heading).toBeVisible();
    const headingId = await heading.getAttribute("id");
    expect(headingId).toBeTruthy();
    await expect(dialog).toHaveAttribute("aria-labelledby", headingId!);

    // Focus moved inside the dialog
    const isFocusInDialog = await dialog.evaluate(
      (el) => el === document.activeElement || el.contains(document.activeElement)
    );
    expect(isFocusInDialog).toBe(true);

    // Open inner Disclosure (SplitAuditCard in Audits tab) -> Escape closes only the disclosure, not the drawer
    await dialog.getByRole("tab", { name: /Audits/i }).click();
    const splitDisclosureBtn = dialog.getByRole("button", { name: /Split: 2 Routes/i });
    await splitDisclosureBtn.click();
    await expect(splitDisclosureBtn).toHaveAttribute("aria-expanded", "true");
    await splitDisclosureBtn.focus();
    await page.keyboard.press("Escape");
    await expect(splitDisclosureBtn).toHaveAttribute("aria-expanded", "false");
    await expect(dialog).toBeVisible();

    // Second Escape closes the dialog and restores focus to navigatorBtn
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(navigatorBtn).toBeFocused();

    // Re-open and close via close button -> restores focus to navigatorBtn
    await page.keyboard.press("Enter");
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Close code inspector" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(navigatorBtn).toBeFocused();
  });

  test("verifies multi-drawer Escape scoping and disconnected trigger fallback focus", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    await sidebarToggle.click();

    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    await expect(sidebar).toBeVisible();

    // Click a symbol in TreeSidebar to open CodeInspectorDrawer while TreeSidebar stays open
    const appSymbolBtn = sidebar.getByRole("button", { name: /App\s+L31/i });
    await appSymbolBtn.click();

    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();
    await expect(sidebar).toBeVisible();

    // Pressing Escape while focus is in CodeInspectorDrawer closes only CodeInspectorDrawer
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(sidebar).toBeVisible();
    await expect(appSymbolBtn).toBeFocused();

    // Re-open CodeInspectorDrawer from TreeSidebar, then move focus into TreeSidebar
    await appSymbolBtn.click();
    await expect(dialog).toBeVisible();

    const closeSidebarBtn = sidebar.getByRole("button", { name: "Close Hierarchy Sidebar" });
    await closeSidebarBtn.focus();
    await expect(closeSidebarBtn).toBeFocused();

    // Pressing Escape while focus is in TreeSidebar closes only TreeSidebar
    await page.keyboard.press("Escape");
    await expect(sidebar).toHaveCount(0);
    await expect(dialog).toBeVisible();

    // Now CodeInspectorDrawer's captured trigger (appSymbolBtn) is disconnected.
    // Pressing Escape closes CodeInspectorDrawer and falls back to sidebarToggle instead of document.body.
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(sidebarToggle).toBeFocused();
  });

  test("verifies VibeNode native inspect button keyboard activation (Enter/Space) and expand button semantics", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Verify VibeNode inspect button has nodrag and nopan
    const inspectEndpointBtn = page.getByRole("button", {
      name: "Inspect api.get_graph (endpoint)",
    });
    await expect(inspectEndpointBtn).toBeVisible();
    await expect(inspectEndpointBtn).toHaveClass(/nodrag/);
    await expect(inspectEndpointBtn).toHaveClass(/nopan/);

    // Hide App via TreeSidebar so api.get_graph has 1 unrevealed callee and CodeInspectorDrawer has 1 unrevealed caller
    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    await page.getByRole("button", { name: "Hide App on canvas" }).first().click();
    await page.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();

    // Verify expand callees and callers buttons have nodrag, nopan, and explicit aria-labels
    const expandCalleesBtn = page.getByRole("button", {
      name: /Reveal 1 downstream callee for api\.get_graph/i,
    });
    await expect(expandCalleesBtn).toBeVisible();
    await expect(expandCalleesBtn).toHaveClass(/nodrag/);
    await expect(expandCalleesBtn).toHaveClass(/nopan/);

    const expandCallersBtn = page.getByRole("button", {
      name: /Reveal 1 upstream caller for src\.CodeInspectorDrawer/i,
    });
    await expect(expandCallersBtn).toBeVisible();
    await expect(expandCallersBtn).toHaveClass(/nodrag/);
    await expect(expandCallersBtn).toHaveClass(/nopan/);

    // Activate VibeNode inspect button with Enter -> opens CodeInspectorDrawer
    await inspectEndpointBtn.focus();
    await expect(inspectEndpointBtn).toBeFocused();
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("dialog", { name: "api.get_graph" });
    await expect(dialog).toBeVisible();

    // Escape closes drawer and returns focus to the VibeNode inspect button
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(inspectEndpointBtn).toBeFocused();

    // Re-open with Space -> opens CodeInspectorDrawer again
    await page.keyboard.press("Space");
    await expect(dialog).toBeVisible();

    // Close via Escape
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(inspectEndpointBtn).toBeFocused();
  });

  test("verifies CodeInspectorDrawer keyboard call-site edge inspection, highlighted call_line, and show-all toggles", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    // Build a graph with >5 incoming callers and >6 outgoing callees for node-app
    const extraCallers = Array.from({ length: 6 }, (_, i) => ({
      id: `caller-${i + 1}`,
      name: `Caller${i + 1}`,
      qualified_name: `src.Caller${i + 1}`,
      kind: "function",
      file_path: `src/caller_${i + 1}.ts`,
      start_line: 10,
      end_line: 30,
    }));
    const extraCallees = Array.from({ length: 7 }, (_, i) => ({
      id: `callee-${i + 1}`,
      name: `Callee${i + 1}`,
      qualified_name: `src.Callee${i + 1}`,
      kind: "function",
      file_path: `src/callee_${i + 1}.ts`,
      start_line: 10,
      end_line: 30,
    }));
    const denseNodes = [...mockNodes, ...extraCallers, ...extraCallees];
    const denseEdges = [
      ...mockEdges,
      ...extraCallers.map((c, i) => ({
        from_node_id: c.id,
        to_node_id: "node-app",
        relation_type: "calls",
        call_line: 15 + i,
      })),
      ...extraCallees.map((c, i) => ({
        from_node_id: "node-app",
        to_node_id: c.id,
        relation_type: "calls",
        call_line: 40 + i,
      })),
    ];

    await page.route("**/api/graph**", async (route) => {
      await route.fulfill({ json: { nodes: denseNodes, edges: denseEdges } });
    });

    await page.route("**/api/source**", async (route) => {
      const url = new URL(route.request().url());
      const filePath = url.searchParams.get("file_path") || "";
      if (filePath.includes("server_api.py")) {
        await route.fulfill({
          json: {
            file_path: filePath,
            start_line: 20,
            end_line: 25,
            source_code: "21: def get_graph():\n22:     return App()\n23: ",
          },
        });
      } else {
        await route.fulfill({
          json: {
            file_path: filePath,
            start_line: 30,
            end_line: 82,
            source_code:
              "30: export default function App() {\n46:   Callee7();\n80:   return <CodeInspectorDrawer />;\n81: }",
          },
        });
      }
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Open CodeInspectorDrawer for App via TreeSidebar
    await page.getByRole("button", { name: /Code Hierarchy Sidebar/i }).click();
    await page
      .getByRole("complementary", { name: "Code Hierarchy" })
      .getByRole("button", { name: /App\s+L31/i })
      .click();

    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();

    // Switch to Connections tab where Incoming Callers and Outgoing Callees live
    await dialog.getByRole("tab", { name: /Connections/i }).click();

    // Initially capped at 5 callers and 6 callees; show-all toggles reveal the rest
    const showAllCallersBtn = dialog.getByRole("button", { name: /Show all 7 callers/i });
    await expect(showAllCallersBtn).toHaveAttribute("aria-expanded", "false");
    await showAllCallersBtn.focus();
    await page.keyboard.press("Enter");
    await expect(dialog.getByRole("button", { name: "Show fewer callers" })).toHaveAttribute(
      "aria-expanded",
      "true"
    );
    await expect(
      dialog.getByRole("button", { name: "L20: Inspect calls edge from Caller6 to App" })
    ).toBeVisible();

    const showAllCalleesBtn = dialog.getByRole("button", { name: /Show all 8 callees/i });
    await expect(showAllCalleesBtn).toHaveAttribute("aria-expanded", "false");
    await showAllCalleesBtn.focus();
    await page.keyboard.press("Space");
    await expect(dialog.getByRole("button", { name: "Show fewer callees" })).toHaveAttribute(
      "aria-expanded",
      "true"
    );

    // Activate outgoing call-site edge button via keyboard (Enter) -> switches to Code tab
    const callee7EdgeBtn = dialog.getByRole("button", {
      name: "L46: Inspect calls edge from App to Callee7",
    });
    await expect(callee7EdgeBtn).toBeVisible();
    await callee7EdgeBtn.focus();
    await page.keyboard.press("Enter");

    // Edge summary banner appears and line 46 is highlighted in source view on the Code tab
    await expect(dialog.getByRole("tab", { name: "Code", exact: true })).toHaveAttribute(
      "aria-selected",
      "true"
    );
    await expect(dialog).toContainText("Edge: src.App → [calls] src.Callee7 at Line 46");
    const highlightedLine46 = dialog.locator('[data-line-number="46"][data-highlighted="true"]');
    await expect(highlightedLine46).toBeVisible();
    await expect(highlightedLine46).toContainText("Callee7()");

    // Switch back to Connections tab and activate incoming caller edge button via keyboard (Space) -> switches to caller source on Code tab and highlights line 22
    await dialog.getByRole("tab", { name: /Connections/i }).click();
    const incomingEdgeBtn = dialog.getByRole("button", {
      name: "L22: Inspect routes edge from get_graph to App",
    });
    await incomingEdgeBtn.focus();
    await page.keyboard.press("Space");

    const callerDialog = page.getByRole("dialog", { name: "api.get_graph" });
    await expect(callerDialog.getByRole("tab", { name: "Code", exact: true })).toHaveAttribute(
      "aria-selected",
      "true"
    );
    await expect(callerDialog).toContainText("Edge: api.get_graph → [routes] src.App at Line 22");
    const highlightedLine22 = callerDialog.locator(
      '[data-line-number="22"][data-highlighted="true"]'
    );
    await expect(highlightedLine22).toBeVisible();
    await expect(highlightedLine22).toContainText("return App()");
  });

  test("verifies WebGPUCanvas tooltip is hoverable with 150ms hover bridge and dismissible via Escape", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Enable GPU Turbo mode via Tools popover
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await page.keyboard.press("Escape");
    const gpuCanvas = page.locator("canvas[role='img']");
    await expect(gpuCanvas).toBeVisible();

    // 1. Keyboard navigator focus shows tooltip; Escape dismisses it without blurring or clearing focusedIndex
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await expect(navigatorBtn).toHaveAttribute("aria-label", /Graph symbol 1 of 3: App/i);

    const tooltip = page.getByRole("tooltip");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("App");
    await expect(tooltip).toHaveCSS("pointer-events", "auto");

    // Press Escape -> hides tooltip, keeps focus on navigatorBtn and keeps Graph symbol 1 of 3
    await page.keyboard.press("Escape");
    await expect(tooltip).toHaveCount(0);
    await expect(navigatorBtn).toBeFocused();
    await expect(navigatorBtn).toHaveAttribute("aria-label", /Graph symbol 1 of 3: App/i);

    // ArrowRight moves to next node and clears dismissal so tooltip re-appears
    await page.keyboard.press("ArrowRight");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("CodeInspectorDrawer");

    // Blur navigator before testing pointer hover
    await navigatorBtn.evaluate((el) => (el as HTMLElement).blur());
    await expect(tooltip).toHaveCount(0);

    // 2. Pointer hover over a canvas node -> shows tooltip, moving onto tooltip keeps it open, moving away hides it
    // Find a node's screen position by using the navigator temporarily to read tooltip coordinates
    await navigatorBtn.focus();
    await expect(tooltip).toBeVisible();
    const tooltipBox = await tooltip.boundingBox();
    expect(tooltipBox).not.toBeNull();
    // Tooltip is placed at (nodeScreenX + 12, nodeScreenY - 12)
    const nodeScreenX = (tooltipBox?.x ?? 0) - 12;
    const nodeScreenY = (tooltipBox?.y ?? 0) + 12;

    await navigatorBtn.evaluate((el) => (el as HTMLElement).blur());
    await expect(tooltip).toHaveCount(0);

    // Move mouse onto the node on the canvas
    await page.mouse.move(nodeScreenX, nodeScreenY);
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("App");

    // Move mouse onto the tooltip itself and wait past the 150ms hover bridge -> tooltip stays visible
    const hoveredTooltipBox = await tooltip.boundingBox();
    expect(hoveredTooltipBox).not.toBeNull();
    await page.mouse.move(
      (hoveredTooltipBox?.x ?? 0) + (hoveredTooltipBox?.width ?? 20) / 2,
      (hoveredTooltipBox?.y ?? 0) + (hoveredTooltipBox?.height ?? 20) / 2
    );
    await page.waitForTimeout(300);
    await expect(tooltip).toBeVisible();

    // Press Escape while pointer is hovering the tooltip -> dismisses immediately
    await page.keyboard.press("Escape");
    await expect(tooltip).toHaveCount(0);

    // Move pointer away onto empty canvas to clear hover state, then re-hover the node -> tooltip shows again
    const canvasBox = await gpuCanvas.boundingBox();
    expect(canvasBox).not.toBeNull();
    const emptyCanvasX = (canvasBox?.x ?? 0) + 10;
    const emptyCanvasY = (canvasBox?.y ?? 0) + 10;
    await page.mouse.move(emptyCanvasX, emptyCanvasY);
    await page.waitForTimeout(250);
    await page.mouse.move(nodeScreenX, nodeScreenY);
    await expect(tooltip).toBeVisible();

    // Move pointer off the node onto empty canvas -> hides after 150ms hover bridge
    await page.mouse.move(emptyCanvasX, emptyCanvasY);
    await page.waitForTimeout(250);
    await expect(tooltip).toHaveCount(0);
  });
});

async function expectNoColorContrastViolations(page: Page, contextLabel: string) {
  const results = await new AxeBuilder({ page })
    .withRules(["color-contrast", "target-size"])
    .analyze();
  expect(
    results.violations,
    `Expected zero color-contrast/target-size violations in ${contextLabel}, found:\n${JSON.stringify(
      results.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => ({
          target: n.target,
          html: n.html,
          failureSummary: n.failureSummary,
        })),
      })),
      null,
      2
    )}`
  ).toEqual([]);
}

async function expectNoTargetSizeViolations(page: Page, contextLabel: string) {
  const results = await new AxeBuilder({ page }).withRules(["target-size"]).analyze();
  expect(
    results.violations,
    `Expected zero target-size violations in ${contextLabel}, found:\n${JSON.stringify(
      results.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => ({
          target: n.target,
          html: n.html,
          failureSummary: n.failureSummary,
        })),
      })),
      null,
      2
    )}`
  ).toEqual([]);
}

async function expectVisibleFocusOutline(locator: Locator, label: string) {
  const style = await locator.evaluate((el) => {
    const computed = window.getComputedStyle(el);
    return {
      isFocusVisible: el.matches(":focus-visible"),
      outlineStyle: computed.outlineStyle,
      outlineWidth: computed.outlineWidth,
      outlineColor: computed.outlineColor,
    };
  });
  expect(style.isFocusVisible, `${label} should match :focus-visible`).toBe(true);
  expect(style.outlineStyle, `${label} should have a visible outlineStyle`).not.toBe("none");
  expect(
    Number.parseFloat(style.outlineWidth),
    `${label} should have at least 2px outlineWidth`
  ).toBeGreaterThanOrEqual(2);
}

async function mockAuditFindings(page: Page) {
  await page.route("**/api/security/audit**", async (route) => {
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
        findings: [
          {
            id: "SEC-APP-1",
            rule_id: "ts:CWE-79",
            cwe_id: "CWE-79",
            category: "injection",
            severity: "CRITICAL",
            title: "Unsanitized render input",
            message: "Escape untrusted values before rendering.",
            file_path: "src/web/src/App.tsx",
            start_line: 35,
            end_line: 40,
            code_hash: "deadbeef1234",
            status: "UNAPPROVED",
            symbol_name: "App",
          },
        ],
      },
    });
  });

  await page.route("**/api/quality/audit**", async (route) => {
    await route.fulfill({
      json: {
        findings: [
          {
            id: "QUAL-APP-1",
            rule_id: "ts:cognitive-complexity",
            severity: "HIGH",
            title: "High cognitive complexity in App",
            message: "Extract subcomponents to reduce nesting.",
            file_path: "src/web/src/App.tsx",
            start_line: 31,
            end_line: 120,
            code_hash: "cafebabe1234",
            status: "UNAPPROVED",
          },
        ],
        complexities: [
          {
            name: "App",
            file_path: "src/web/src/App.tsx",
            start_line: 31,
            end_line: 120,
            cognitive_complexity: 18,
            cyclomatic_complexity: 10,
          },
        ],
      },
    });
  });
}

test.describe("WCAG 2.2 AA contrast tokens and global focus rings", () => {
  test("passes axe-core color-contrast across Map Room, Code Inspector, Quality Gate, Docs, and Error Banner", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await mockAuditFindings(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // 1. Map Room default state
    await expect(page.getByRole("main", { name: "Architecture Map Room" })).toBeVisible();
    await expectNoColorContrastViolations(page, "Map Room");

    // 2. Map Room with active Trace (Route 1 & Route 2)
    await page.getByRole("button", { name: "Tracepath" }).click();
    await page.getByLabel("From symbol").fill("src.App");
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();
    await expect(page.getByRole("button", { name: /Route 1/i })).toBeVisible();
    await expectNoColorContrastViolations(page, "Map Room (Trace Route 1)");

    await page.getByRole("button", { name: /Route 2/i }).click();
    await expectNoColorContrastViolations(page, "Map Room (Trace Route 2)");
    await page.getByRole("button", { name: "Clear tracepath" }).click();

    // 3. Code Inspector Drawer with Split, Security, and Quality audit cards
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await page.keyboard.press("Escape");
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    await expect(page.getByRole("button", { name: "Close code inspector" })).toBeVisible();
    await page.getByRole("tab", { name: /Audits/i }).click();
    await expect(page.getByRole("button", { name: /Unsanitized render input/i })).toBeVisible();
    await expect(
      page.getByRole("button", { name: /High cognitive complexity in App/i })
    ).toBeVisible();

    await page.getByRole("button", { name: "Approve Split" }).click();
    await expect(page.getByRole("button", { name: "Confirm Baseline" })).toBeVisible();
    await expectNoColorContrastViolations(page, "Code Inspector Drawer");

    await page.getByRole("button", { name: "Close code inspector" }).click();

    // 4. Quality Gate workspace
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "Unified AI Quality Gate" })
    ).toBeVisible();
    await expectNoColorContrastViolations(page, "Quality Gate");

    // 5. Docs Workspace (Search Results + Catalogs)
    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "Documentation Search" })
    ).toBeVisible();
    await expectNoColorContrastViolations(page, "Docs Workspace (Search)");

    const catalogsTab = page.getByRole("tab", { name: /Catalogs/i });
    if ((await catalogsTab.count()) > 0) {
      await catalogsTab.click();
      await expectNoColorContrastViolations(page, "Docs Workspace (Catalogs)");
    }

    // 6. Error Banner in StatusOverlays
    await page.route("**/api/graph**", async (route) => {
      await route.fulfill({ status: 500, json: { detail: "Backend unavailable" } });
    });
    await page.reload();
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
    await expectNoColorContrastViolations(page, "StatusOverlays Error Banner");
  });

  test("enforces 24x24px minimum target sizes and zero axe-core target-size violations across all 5 views", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await mockAuditFindings(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await expect(page.getByRole("main", { name: "Architecture Map Room" })).toBeVisible();

    // 1. Map Room + SearchInput clear button non-overlap + TreeSidebar open
    const symbolSearch = page.getByLabel("Search symbols");
    await symbolSearch.fill("App");
    const clearSymbolSearch = page.getByRole("button", { name: "Clear symbol search" });
    await expect(clearSymbolSearch).toBeVisible();
    const searchInputBox = await symbolSearch.boundingBox();
    const clearBtnBox = await clearSymbolSearch.boundingBox();
    expect(searchInputBox).not.toBeNull();
    expect(clearBtnBox).not.toBeNull();
    expect(clearBtnBox?.width ?? 0).toBeGreaterThanOrEqual(24);
    expect(clearBtnBox?.height ?? 0).toBeGreaterThanOrEqual(24);
    // Clear button must not overlap the text input bounding box
    const overlapsHorizontally =
      (clearBtnBox?.x ?? 0) < (searchInputBox?.x ?? 0) + (searchInputBox?.width ?? 0) &&
      (clearBtnBox?.x ?? 0) + (clearBtnBox?.width ?? 0) > (searchInputBox?.x ?? 0);
    expect(overlapsHorizontally).toBe(false);

    // Open TreeSidebar if not already open
    const treeToggle = page.getByRole("button", { name: /Code Hierarchy|Hierarchy/i }).first();
    if (
      (await page.getByRole("complementary", { name: "Code Hierarchy" }).count()) === 0 &&
      (await treeToggle.count()) > 0
    ) {
      await treeToggle.click();
    }
    await expectNoTargetSizeViolations(page, "Map Room + TreeSidebar");
    await clearSymbolSearch.click();

    // 2. Filter Panel expanded (disclosure buttons + checkbox label rows >= 24px)
    const filterToggle = page.getByRole("button", { name: /Layout & Filters/i });
    await expect(filterToggle).toBeVisible();
    await filterToggle.click();
    await expect(page.getByRole("button", { name: /Symbols \(/i })).toBeVisible();
    await expectNoTargetSizeViolations(page, "Filter Panel");

    const filterCheckboxLabels = page
      .locator("label")
      .filter({ has: page.locator('input[type="checkbox"]') });
    const labelCount = await filterCheckboxLabels.count();
    expect(labelCount).toBeGreaterThan(0);
    for (let i = 0; i < labelCount; i++) {
      const box = await filterCheckboxLabels.nth(i).boundingBox();
      if (box && box.width > 0 && box.height > 0) {
        expect(box.height, `Checkbox label #${i} should be >= 24px tall`).toBeGreaterThanOrEqual(
          24
        );
      }
    }

    // Collapse Filter Panel before opening Code Inspector
    const hideFilterBtn = page.getByRole("button", { name: "Hide", exact: true });
    if ((await hideFilterBtn.count()) > 0) {
      await hideFilterBtn.click();
    }

    // 3. Code Inspector Drawer open with connections
    const inspectBtn = page.getByRole("button", { name: /^Inspect /i }).first();
    if ((await inspectBtn.count()) > 0) {
      const inspectSize = await inspectBtn.evaluate((el) => {
        const htmlEl = el as HTMLElement;
        return { width: htmlEl.offsetWidth, height: htmlEl.offsetHeight };
      });
      expect(inspectSize.width).toBeGreaterThanOrEqual(24);
      expect(inspectSize.height).toBeGreaterThanOrEqual(24);
      await inspectBtn.click();
    } else {
      await page.getByRole("button", { name: "Tools", exact: true }).click();
      await page.getByRole("button", { name: /GPU Turbo/i }).click();
      await page.keyboard.press("Escape");
      const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
      await navigatorBtn.focus();
      await page.keyboard.press("Enter");
    }
    const closeInspectorBtn = page.getByRole("button", { name: "Close code inspector" });
    await expect(closeInspectorBtn).toBeVisible();
    const closeInspectorBox = await closeInspectorBtn.boundingBox();
    expect(closeInspectorBox?.width ?? 0).toBeGreaterThanOrEqual(24);
    expect(closeInspectorBox?.height ?? 0).toBeGreaterThanOrEqual(24);
    await expectNoTargetSizeViolations(page, "Code Inspector Drawer");
    await closeInspectorBtn.click();

    // 4. Dashboard / Quality Gate workspace
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "Unified AI Quality Gate" })
    ).toBeVisible();
    const triageSearch = page.getByLabel("Filter symbols or files");
    if ((await triageSearch.count()) > 0) {
      await triageSearch.fill("App");
      await expect(page.getByRole("button", { name: "Clear triage filter" })).toBeVisible();
    }
    await expectNoTargetSizeViolations(page, "Dashboard (Quality Gate)");

    // 5. Docs Workspace with SearchInput clear button + DocChunkCard
    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "Documentation Search" })
    ).toBeVisible();
    const docsSearch = page.getByLabel("Search documentation");
    await docsSearch.fill("architecture");
    await expect(page.getByRole("button", { name: "Clear documentation search" })).toBeVisible();
    await expectNoTargetSizeViolations(page, "Docs Workspace");
  });

  test("renders visible 2px :focus-visible outlines via Tab in standard and forced-colors modes", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await mockAuditFindings(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const verifyTabFocusAcrossApp = async (modeLabel: string) => {
      // Map Room: Tab onto workspace tab and search input
      const mapTab = page.getByRole("tab", { name: "Map Room" });
      await mapTab.click();
      await page.keyboard.press("Tab");
      const activeAfterTab = page.locator(":focus");
      await expectVisibleFocusOutline(activeAfterTab, `${modeLabel} Map Room header control`);

      const symbolSearch = page.getByLabel("Search symbols");
      await symbolSearch.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await expect(symbolSearch).toBeFocused();
      await expectVisibleFocusOutline(symbolSearch, `${modeLabel} symbol search input`);

      // Open Code Inspector via GPU Turbo keyboard navigator and verify audit disclosure triggers
      const toolsBtn = page.getByRole("button", { name: "Tools", exact: true });
      await toolsBtn.click();
      const gpuToggle = page.getByRole("button", { name: /GPU/i });
      if ((await gpuToggle.getAttribute("aria-pressed")) !== "true") {
        await gpuToggle.click();
      }
      await page.keyboard.press("Escape");
      const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
      await navigatorBtn.focus();
      await page.keyboard.press("Enter");

      await page.getByRole("tab", { name: /Audits/i }).click();
      const securityTrigger = page.getByRole("button", { name: /Unsanitized render input/i });
      await expect(securityTrigger).toBeVisible();
      await securityTrigger.focus();
      // Trigger keyboard modality via Shift+Tab then Tab
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await expect(securityTrigger).toBeFocused();
      await expectVisibleFocusOutline(
        securityTrigger,
        `${modeLabel} SecurityAuditCard disclosure trigger`
      );

      const qualityTrigger = page.getByRole("button", {
        name: /High cognitive complexity in App/i,
      });
      await expect(qualityTrigger).toBeVisible();
      await qualityTrigger.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await expect(qualityTrigger).toBeFocused();
      await expectVisibleFocusOutline(
        qualityTrigger,
        `${modeLabel} QualityAuditCard disclosure trigger`
      );

      await page.getByRole("button", { name: "Close code inspector" }).click();

      // Docs Workspace: verify search input and expand button focus-visible
      await page.getByRole("tab", { name: "Docs" }).click();
      const docsSearch = page.getByLabel("Search documentation");
      await expect(docsSearch).toBeVisible();
      await docsSearch.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await expect(docsSearch).toBeFocused();
      await expectVisibleFocusOutline(docsSearch, `${modeLabel} Docs search input`);

      const expandChunkBtn = page.getByRole("button", { name: /Expand docs\/ARCHITECTURE\.md/i });
      await expect(expandChunkBtn).toBeVisible();
      await expandChunkBtn.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await expect(expandChunkBtn).toBeFocused();
      await expectVisibleFocusOutline(expandChunkBtn, `${modeLabel} DocChunkCard expand button`);

      // Return to Map Room for next mode
      await page.getByRole("tab", { name: "Map Room" }).click();
    };

    await verifyTabFocusAcrossApp("Standard mode");

    await page.emulateMedia({ forcedColors: "active" });
    await verifyTabFocusAcrossApp("Forced-colors mode");
  });
});

test.describe("WCAG 2.2 SC 4.1.3 StatusRegion and LiveAnnouncer", () => {
  test("mounts persistent empty polite and assertive root announcers on initial load and announces WebGPU keyboard nav", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Persistent root announcer containers exist from initial load and start empty
    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    const assertiveAnnouncer = page.locator('[data-announcer="assertive"]');
    await expect(politeAnnouncer).toHaveCount(1);
    await expect(assertiveAnnouncer).toHaveCount(1);
    await expect(politeAnnouncer).toHaveAttribute("role", "status");
    await expect(politeAnnouncer).toHaveAttribute("aria-live", "polite");
    await expect(politeAnnouncer).toHaveAttribute("aria-atomic", "true");
    await expect(politeAnnouncer).toHaveClass(/sr-only/);
    await expect(politeAnnouncer).toHaveText("");

    await expect(assertiveAnnouncer).toHaveAttribute("role", "alert");
    await expect(assertiveAnnouncer).toHaveAttribute("aria-live", "assertive");
    await expect(assertiveAnnouncer).toHaveAttribute("aria-atomic", "true");
    await expect(assertiveAnnouncer).toHaveClass(/sr-only/);
    await expect(assertiveAnnouncer).toHaveText("");

    // AgentRadarBadge mounts a pre-mounted polite status region next to Follow AI Agent inside Tools popover
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    const followAgentBtn = page.getByRole("button", { name: "Follow AI Agent" });
    const radarStatus = followAgentBtn.locator("xpath=following-sibling::span[@role='status']");
    await expect(radarStatus).toHaveCount(1);
    await expect(radarStatus).toHaveAttribute("aria-live", "polite");
    await expect(radarStatus).toHaveAttribute("aria-atomic", "true");

    // WebGPUCanvas keyboard navigation announces via root polite announcer (no duplicate local live region)
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await page.keyboard.press("Escape");
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await expect(politeAnnouncer).toContainText("App, function, 1 of 3");
    await page.keyboard.press("ArrowRight");
    await expect(politeAnnouncer).toContainText("CodeInspectorDrawer, function, 2 of 3");
  });

  test("announces StatusOverlays loading politely and graph fetch errors assertively without moving focus", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    let releaseGraph!: () => void;
    const graphGate = new Promise<void>((resolve) => {
      releaseGraph = resolve;
    });

    await page.route("**/api/graph**", async (route) => {
      await graphGate;
      await route.fulfill({ status: 500, json: { detail: "Graph service unavailable" } });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Polite loading StatusRegion while graph fetch is pending
    const loadingStatus = page.locator('[role="status"]').filter({
      hasText: "Syncing VibeTrace...",
    });
    await expect(loadingStatus).toBeVisible();
    await expect(loadingStatus).toHaveAttribute("aria-live", "polite");
    await expect(loadingStatus).toHaveAttribute("aria-atomic", "true");

    // Resolve with error -> assertive root announcer announces error, Retry button visible
    releaseGraph();
    const assertiveAnnouncer = page.locator('[data-announcer="assertive"]');
    await expect(assertiveAnnouncer).toContainText("Error:");
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Retry" })).not.toBeFocused();
  });

  test("debounces TreeSidebar filter counts and exposes polite empty state StatusRegion", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    if ((await sidebarToggle.getAttribute("aria-pressed")) !== "true") {
      await sidebarToggle.click();
    }

    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    const symbolSearch = page.getByLabel("Search symbols");

    // Track mutations on the polite announcer to confirm rapid typing only announces settled count
    await page.evaluate(() => {
      const el = document.querySelector('[data-announcer="polite"]');
      (window as unknown as { __announcements: string[] }).__announcements = [];
      if (!el) return;
      const observer = new MutationObserver(() => {
        const text = (el.textContent || "").trim();
        if (text) {
          (window as unknown as { __announcements: string[] }).__announcements.push(text);
        }
      });
      observer.observe(el, { childList: true, characterData: true, subtree: true });
    });

    // Rapidly type "A", "Ap", "App" within debounce window
    await symbolSearch.fill("A");
    await page.waitForTimeout(50);
    await symbolSearch.fill("Ap");
    await page.waitForTimeout(50);
    await symbolSearch.fill("App");

    await expect(politeAnnouncer).toHaveText("1 symbol shown in Code Hierarchy");
    const announcements = await page.evaluate(
      () => (window as unknown as { __announcements: string[] }).__announcements
    );
    expect(announcements).toEqual(["1 symbol shown in Code Hierarchy"]);

    // Non-matching filter shows polite empty-state StatusRegion
    await symbolSearch.fill("nonexistent_symbol_xyz");
    const emptyStatus = page.locator('[role="status"]').filter({
      hasText: "No symbols match current filter.",
    });
    await expect(emptyStatus).toBeVisible();
    await expect(emptyStatus).toHaveAttribute("aria-live", "polite");
    await expect(emptyStatus).toHaveAttribute("aria-atomic", "true");
  });

  test("announces TracePathBar reachable counts, assertive traceError, and polite hop summary", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    let traceShouldFail = true;
    await page.route("**/api/trace**", async (route) => {
      if (traceShouldFail) {
        await route.fulfill({
          json: {
            found: false,
            from_symbol: "src.App",
            to_symbol: "missing.Symbol",
            node_ids: [],
            hops: [],
          },
        });
      } else {
        await route.fulfill({
          json: {
            found: true,
            from_symbol: "src.App",
            to_symbol: "src.CodeInspectorDrawer",
            node_ids: ["node-app", "node-drawer"],
            hops: [
              {
                step_index: 1,
                from_node: mockNodes[0],
                to_node: mockNodes[1],
                call_line: 80,
              },
            ],
            paths: [],
            split_points: [],
          },
        });
      }
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    await page.getByRole("button", { name: "Tracepath" }).click();
    await page.getByLabel("From symbol").fill("src.App");
    await expect(politeAnnouncer).toContainText("1 reachable symbol from src.App");

    // Failed trace renders assertive role="alert" StatusRegion
    await page.getByLabel("To symbol").fill("missing.Symbol");
    await page.getByRole("button", { name: "Trace", exact: true }).click();
    const traceAlert = page.locator('[role="alert"]').filter({
      hasText: "No execution path found between 'src.App' and 'missing.Symbol'.",
    });
    await expect(traceAlert).toBeVisible();
    await expect(traceAlert).toHaveAttribute("aria-live", "assertive");
    await expect(traceAlert).toHaveAttribute("aria-atomic", "true");

    // Successful trace renders polite role="status" hop summary
    traceShouldFail = false;
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();
    const hopStatus = page.locator('[role="status"]').filter({ hasText: "1 hop(s):" });
    await expect(hopStatus).toBeVisible();
    await expect(hopStatus).toHaveAttribute("aria-live", "polite");
    await expect(hopStatus).toHaveAttribute("aria-atomic", "true");
  });

  test("announces VibeBundleButton packing/copied states, CodeInspectorDrawer loading/errors, and CallerGuardBadge loading", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    let releaseSource!: () => void;
    const sourceGate = new Promise<void>((resolve) => {
      releaseSource = resolve;
    });
    let releaseGuard!: () => void;
    const guardGate = new Promise<void>((resolve) => {
      releaseGuard = resolve;
    });
    let releaseBundle!: () => void;
    const bundleGate = new Promise<void>((resolve) => {
      releaseBundle = resolve;
    });

    await page.route("**/api/source**", async (route) => {
      await sourceGate;
      await route.fulfill({ status: 500, json: { detail: "Source file unreadable" } });
    });

    await page.route("**/api/vibe/guard**", async (route) => {
      await guardGate;
      await route.fulfill({
        json: {
          found: true,
          symbol: "App",
          total_callers: 0,
          callers: [],
          safety_advisory: "Safe",
        },
      });
    });

    await page.route("**/api/vibe/bundle**", async (route) => {
      await bundleGate;
      await route.fulfill({
        json: {
          intent: "App",
          target_symbol: "App",
          token_budget: 1500,
          estimated_tokens: 420,
          formatted_prompt: "# Vibe Bundle for App",
        },
      });
    });

    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async () => undefined,
        },
        configurable: true,
      });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Open CodeInspectorDrawer via WebGPU keyboard navigator
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await page.keyboard.press("Escape");
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    // Polite loading StatusRegions in CodeInspectorDrawer (Code tab) and CallerGuardBadge (Connections tab)
    const sourceLoading = page
      .locator('[role="status"]')
      .filter({ hasText: "Loading source slice..." });
    await expect(sourceLoading).toBeVisible();
    await expect(sourceLoading).toHaveAttribute("aria-live", "polite");

    await page.getByRole("tab", { name: /Connections/i }).click();
    const guardLoading = page
      .locator('[role="status"]')
      .filter({ hasText: "Checking caller guard..." });
    await expect(guardLoading).toBeVisible();
    await expect(guardLoading).toHaveAttribute("aria-live", "polite");

    // Release guard & source -> assertive role="alert" for source error on Code tab
    releaseGuard();
    await page.getByRole("tab", { name: "Code", exact: true }).click();
    releaseSource();
    const sourceError = page.locator('[role="alert"]').filter({
      hasText: "Source file unreadable",
    });
    await expect(sourceError).toBeVisible();
    await expect(sourceError).toHaveAttribute("aria-live", "assertive");
    await expect(sourceError).toHaveAttribute("aria-atomic", "true");

    // Activate VibeBundleButton -> announces packing then copied confirmation with token count
    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    const copyBundleBtn = page.getByRole("button", { name: /Copy Vibe Bundle/i });
    await copyBundleBtn.click();
    await expect(politeAnnouncer).toHaveText("Packing Vibe Bundle...");

    releaseBundle();
    await expect(politeAnnouncer).toHaveText("Copied Vibe Bundle (420 tokens)");
  });

  test("exposes polite and assertive StatusRegions in Docs and Quality Gate workspaces", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    let releaseCatalogs!: () => void;
    const catalogsGate = new Promise<void>((resolve) => {
      releaseCatalogs = resolve;
    });
    let releaseReview!: () => void;
    const reviewGate = new Promise<void>((resolve) => {
      releaseReview = resolve;
    });

    await page.route("**/api/docs/catalogs**", async (route) => {
      await catalogsGate;
      await route.fulfill({ json: [] });
    });

    await page.route("**/api/docs/search**", async (route) => {
      await route.fulfill({ json: [] });
    });

    await page.route("**/api/review**", async (route) => {
      await reviewGate;
      await route.fulfill({
        json: {
          passed: false,
          scope: "changed",
          changed_files: ["src/web/src/App.tsx"],
          unapproved_security_count: 0,
          modified_security_count: 0,
          total_security_count: 0,
          new_splits_count: 1,
          modified_splits_count: 0,
          total_splits_count: 1,
          approved_splits_count: 0,
          modified_symbols_with_callers: 0,
          all_splits: [
            {
              node_id: "node-app",
              symbol: "App",
              qualified_name: "src.App",
              file_path: "src/web/src/App.tsx",
              start_line: 31,
              end_line: 120,
              code_hash: "abcdef12",
              branches_count: 2,
              status: "NEW_UNAPPROVED",
            },
          ],
          all_security_findings: [],
          actions_required: [],
        },
      });
    });

    await page.route("**/api/splits/approve**", async (route) => {
      await route.fulfill({ status: 500, json: { detail: "Approval backend error" } });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Quality Gate: polite loading panel, then assertive actionError alert
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    const scanStatus = page.locator('[role="status"]').filter({
      hasText: "Running Unified AI Quality Gate scan...",
    });
    await expect(scanStatus).toBeVisible();
    await expect(scanStatus).toHaveAttribute("aria-live", "polite");
    await expect(scanStatus).toHaveAttribute("aria-atomic", "true");

    releaseReview();
    await page.getByRole("tab", { name: /Architectural Splits/i }).click();
    await page.getByRole("button", { name: "Approve Baseline" }).click();
    await page.getByLabel("Approval rationale").fill("Verified split baseline");
    await page.getByRole("button", { name: "Confirm Baseline" }).click();
    const dashboardAlert = page.locator('[role="alert"]').filter({
      hasText: "Request failed with status code 500",
    });
    await expect(dashboardAlert).toBeVisible();
    await expect(dashboardAlert).toHaveAttribute("aria-live", "assertive");
    await expect(dashboardAlert).toHaveAttribute("aria-atomic", "true");
    await expect(
      page.locator('[role="alert"]').filter({ hasText: "Approval backend error" })
    ).toBeVisible();

    // Docs workspace: polite library loading status and empty search status
    await page.getByRole("tab", { name: "Docs" }).click();
    const catalogsLoading = page.locator('[role="status"]').filter({
      hasText: "Loading libraries...",
    });
    await expect(catalogsLoading).toBeVisible();
    await expect(catalogsLoading).toHaveAttribute("aria-live", "polite");

    releaseCatalogs();
    const emptyDocsStatus = page.locator('[role="status"]').filter({
      hasText: "No matching documents found",
    });
    await expect(emptyDocsStatus).toBeVisible();
    await expect(emptyDocsStatus).toHaveAttribute("aria-live", "polite");
    await expect(emptyDocsStatus).toHaveAttribute("aria-atomic", "true");
  });

  test("announces Dashboard scan completion, triage filter counts, and Docs sync/search errors without fake zero-match", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    let indexCalls = 0;
    await page.route("**/api/docs/index**", async (route) => {
      indexCalls += 1;
      await route.fulfill({ json: { ok: true } });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const politeAnnouncer = page.locator('[data-announcer="polite"]');

    // Switch to Quality Gate -> scan completes and politely announces verdict summary
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(politeAnnouncer).toContainText("Quality Gate scan complete: action required");

    // Re-run Gate -> announces scan start then completion
    await page.getByRole("button", { name: "Re-run Gate" }).click();
    await expect(politeAnnouncer).toContainText("Quality Gate scan complete: action required");

    // Filter triage table -> debounced polite announcement
    const triageFilter = page.getByLabel("Filter symbols or files");
    await triageFilter.fill("App");
    await expect(politeAnnouncer).toHaveText("Showing 1 untested symbol.", { timeout: 2500 });

    // Switch to Security tab and toggle Unapproved & CVEs
    await page.getByRole("tab", { name: /Security, IaC & Secrets/i }).click();
    await triageFilter.fill("");
    await expect(politeAnnouncer).toHaveText("Showing 1 security finding.", { timeout: 2500 });
    await page.getByRole("button", { name: /CVEs \(1\)/i }).click();
    await expect(politeAnnouncer).toHaveText("Showing 1 CVE security finding.", { timeout: 2500 });

    // Switch to Docs Workspace and trigger Refresh All
    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "Documentation Search" })
    ).toBeVisible();

    await page.getByRole("button", { name: "Refresh All" }).click();
    await expect(politeAnnouncer).toHaveText("Synced all documentation catalogs.");
    expect(indexCalls).toBe(1);

    // Fail /api/docs/search -> assertive error alert renders and zero-match status is NOT shown
    await page.route("**/api/docs/search**", async (route) => {
      await route.fulfill({
        status: 500,
        json: { detail: "Embedding service offline" },
      });
    });

    const docsSearch = page.getByLabel("Search documentation");
    await docsSearch.fill("security");
    await page.getByRole("button", { name: "Search", exact: true }).click();

    const searchErrorAlert = page.locator('[role="alert"]').filter({
      hasText: "Embedding service offline",
    });
    await expect(searchErrorAlert).toBeVisible();
    await expect(searchErrorAlert).toHaveAttribute("aria-live", "assertive");
    await expect(
      page.locator('[role="status"]').filter({ hasText: "No documentation chunks matched" })
    ).toBeHidden();
  });

  test("announces Map Room audit approvals, prompt copies, bookmark mutations, and VibeBundle failures", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    await page.route("**/api/quality/audit**", async (route) => {
      await route.fulfill({
        json: {
          total_functions_audited: 1,
          high_complexity_functions: 1,
          unapproved_count: 1,
          complexities: [{ name: "App", start_line: 31, end_line: 120, cognitive_complexity: 26 }],
          findings: [
            {
              id: "QUAL-1",
              rule_id: "ts:cognitive-complexity",
              severity: "HIGH",
              title: "High cognitive complexity",
              message: "Split nested conditionals.",
              file_path: "src/web/src/App.tsx",
              start_line: 31,
              end_line: 120,
              code_hash: "abc123",
              status: "UNAPPROVED",
            },
          ],
        },
      });
    });

    await page.route("**/api/quality/approve**", async (route) => {
      await route.fulfill({ json: { ok: true } });
    });

    await page.route("**/api/splits/approve**", async (route) => {
      await route.fulfill({ json: { ok: true } });
    });

    await page.route("**/api/vibe/bundle**", async (route) => {
      await route.fulfill({ status: 503, json: { detail: "Bundle packer unavailable" } });
    });

    await page.route("**/api/saved-traces/**", async (route) => {
      if (route.request().method() === "DELETE") {
        await route.fulfill({ status: 500, json: { detail: "Cannot delete bookmark" } });
        return;
      }
      await route.continue();
    });

    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    const assertiveAnnouncer = page.locator('[data-announcer="assertive"]');

    // TracePathBar: save bookmark announces politely, delete failure surfaces in assertive StatusRegion
    await page.getByRole("button", { name: "Tracepath", exact: true }).click();
    await page.getByLabel("From symbol").fill("src.App");
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();
    await page.getByRole("button", { name: "Save" }).click();
    await page.getByLabel("Bookmark Name:").fill("CoreFlow");
    await page
      .locator("form")
      .filter({ hasText: "Bookmark Name:" })
      .getByRole("button", { name: "Save" })
      .click();
    await expect(politeAnnouncer).toHaveText("Saved trace bookmark CoreFlow.");

    await page.getByLabel("Saved Architectural Traces").selectOption("1");
    await page.getByRole("button", { name: "Delete saved bookmark" }).click();
    const deleteError = page.locator('[role="alert"]').filter({
      hasText: "Cannot delete bookmark",
    });
    await expect(deleteError).toBeVisible();
    await expect(deleteError).toHaveAttribute("aria-live", "assertive");

    // Open CodeInspectorDrawer for src.App
    await page.getByRole("button", { name: "Inspect src.App (function)" }).click();

    // VibeBundleButton API failure announces assertively
    await page.getByRole("button", { name: /Copy Vibe Bundle/i }).click();
    await expect(assertiveAnnouncer).toHaveText(
      "Failed to pack Vibe Bundle: Bundle packer unavailable"
    );

    // SplitAuditCard approval announces politely
    await page.getByRole("tab", { name: /Audits/i }).click();
    await page.getByRole("button", { name: "Approve Split" }).click();
    await page.getByLabel("Review rationale").fill("Intentional multi-route split");
    await page.getByRole("button", { name: "Confirm Baseline" }).click();
    await expect(politeAnnouncer).toHaveText("Approved split baseline for App.");

    // QualityAuditCard copy prompt & approve announce politely
    await page.getByRole("button", { name: /High cognitive complexity/i }).click();
    await page.getByRole("button", { name: /Copy Prompt/i }).click();
    await expect(politeAnnouncer).toHaveText("Copied fix prompt for High cognitive complexity.");

    await page.getByRole("button", { name: "Approve Finding", exact: true }).click();
    await page.getByLabel("Approval rationale").fill("Acceptable complexity for router");
    await page.getByRole("button", { name: "Confirm Approval", exact: true }).click();
    await expect(politeAnnouncer).toHaveText("Approved quality finding High cognitive complexity.");
  });
});

async function assertNoReflowClipping(page: Page, viewportWidth: number) {
  const result = await page.evaluate((vw) => {
    const docScrollWidth = document.documentElement.scrollWidth;
    const selectors = 'button, a[href], input, select, textarea, [role="tab"], [role="button"]';
    const clipped: Array<{ tag: string; label: string; left: number; right: number }> = [];

    for (const el of Array.from(document.querySelectorAll<HTMLElement>(selectors))) {
      // Skip elements inside the 2D pannable ReactFlow diagram canvas (SC 1.4.10 diagram exception)
      if (el.closest(".react-flow__viewport")) continue;
      const style = window.getComputedStyle(el);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        style.opacity === "0" ||
        el.classList.contains("sr-only") ||
        el.closest(".sr-only")
      ) {
        continue;
      }
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      if (rect.left < -1 || rect.right > vw + 1) {
        clipped.push({
          tag: el.tagName.toLowerCase(),
          label: (el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 60),
          left: Math.round(rect.left),
          right: Math.round(rect.right),
        });
      }
    }

    return { docScrollWidth, clipped };
  }, viewportWidth);

  expect(
    result.docScrollWidth,
    `Document scrollWidth (${result.docScrollWidth}) exceeded viewport (${viewportWidth})`
  ).toBeLessThanOrEqual(viewportWidth);
  expect(
    result.clipped,
    `Clipped interactive controls at ${viewportWidth}px: ${JSON.stringify(result.clipped)}`
  ).toEqual([]);
}

async function assertNoTextResizeClipping(page: Page, viewportWidth: number) {
  const result = await page.evaluate((vw) => {
    const docScrollWidth = document.documentElement.scrollWidth;
    const clippedControls: Array<{
      selector: string;
      text: string;
      scrollHeight: number;
      clientHeight: number;
      scrollWidth: number;
      clientWidth: number;
    }> = [];

    const controlSelector =
      ".vibe-btn, .vibe-segment-btn, .vibe-stat-chip, .vibe-badge, .vibe-header h1";
    for (const el of Array.from(document.querySelectorAll<HTMLElement>(controlSelector))) {
      if (el.closest(".react-flow__viewport")) continue;
      const style = window.getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") continue;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;

      const verticallyClipped =
        style.overflowY === "hidden" && el.scrollHeight > el.clientHeight + 2;
      const horizontallyClipped =
        (style.overflowX === "hidden" || style.textOverflow === "ellipsis") &&
        el.scrollWidth > el.clientWidth + 2;
      const exceedsViewport = rect.right > vw + 1;

      if (verticallyClipped || horizontallyClipped || exceedsViewport) {
        clippedControls.push({
          selector: el.className || el.tagName.toLowerCase(),
          text: (el.textContent || "").trim().slice(0, 50),
          scrollHeight: el.scrollHeight,
          clientHeight: el.clientHeight,
          scrollWidth: el.scrollWidth,
          clientWidth: el.clientWidth,
        });
      }
    }

    return { docScrollWidth, clippedControls };
  }, viewportWidth);

  expect(result.docScrollWidth).toBeLessThanOrEqual(viewportWidth);
  expect(
    result.clippedControls,
    `Clipped controls at 200% text resize (${viewportWidth}px): ${JSON.stringify(result.clippedControls)}`
  ).toEqual([]);
}

test.describe("WCAG 2.2 SC 1.4.10 Reflow (320x568) and SC 1.4.4 Resize Text (200%)", () => {
  test("reflows all 5 views cleanly at 320x568 with zero horizontal overflow, zero clipped controls, and zero axe-core violations", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto("/");

    // 1. Map Room default at 320x568
    await expect(page.getByRole("main", { name: "Architecture Map Room" })).toBeVisible();
    await assertNoReflowClipping(page, 320);

    // Verify header Tools disclosure works at 320px without clipping
    const mapToolsBtn = page.getByRole("button", { name: "Tools", exact: true });
    await expect(mapToolsBtn).toBeVisible();
    await expect(mapToolsBtn).toHaveAttribute("aria-expanded", "false");
    await mapToolsBtn.click();
    await expect(mapToolsBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("button", { name: "Hierarchical Explorer" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Follow AI Agent" })).toBeVisible();
    await expect(page.getByRole("button", { name: /GPU Turbo/i })).toBeVisible();
    await assertNoReflowClipping(page, 320);
    await page.keyboard.press("Escape");
    await expect(mapToolsBtn).toHaveAttribute("aria-expanded", "false");

    const mapDefaultAxe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .exclude(".react-flow__viewport")
      .analyze();
    expect(mapDefaultAxe.violations).toEqual([]);

    // 2. Map Room with TreeSidebar open at 320x568
    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    await sidebarToggle.click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    await expect(sidebar).toBeVisible();
    await assertNoReflowClipping(page, 320);

    // 3. Map Room with CodeInspectorDrawer open at 320x568
    await sidebar.getByRole("button", { name: /App\s+L31/i }).click();
    const inspector = page.getByRole("dialog", { name: "src.App" });
    await expect(inspector).toBeVisible();
    // Close TreeSidebar so CodeInspectorDrawer is clearly visible and audited
    await page.getByRole("button", { name: "Close Hierarchy Sidebar" }).click();
    await expect(sidebar).toHaveCount(0);
    await assertNoReflowClipping(page, 320);

    const inspectorAxe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .exclude(".react-flow__viewport")
      .analyze();
    expect(inspectorAxe.violations).toEqual([]);

    await page.keyboard.press("Escape");
    await expect(inspector).toHaveCount(0);

    // 4. Map Room with FilterPanel open at 320x568
    await page.getByRole("button", { name: /Layout & Filters/i }).click();
    await expect(page.getByRole("button", { name: "Hide" })).toBeVisible();
    await assertNoReflowClipping(page, 320);

    const filterAxe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .exclude(".react-flow__viewport")
      .analyze();
    expect(filterAxe.violations).toEqual([]);

    await page.getByRole("button", { name: "Hide" }).click();

    // 5. Quality Gate Dashboard at 320x568
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "Unified AI Quality Gate" })
    ).toBeVisible();
    await assertNoReflowClipping(page, 320);

    await page.getByRole("tab", { name: /Architectural Splits/i }).click();
    await assertNoReflowClipping(page, 320);

    await page.getByRole("tab", { name: /Security, IaC & Secrets/i }).click();
    await assertNoReflowClipping(page, 320);

    const dashboardAxe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .analyze();
    expect(dashboardAxe.violations).toEqual([]);

    // 6. Docs Workspace at 320x568 — both Doc Libraries and Documentation Search results reachable by vertical scroll
    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(page.getByText(/Doc Libraries \(1\)/i)).toBeVisible();
    const docsHeading = page.getByRole("heading", { level: 1, name: "Documentation Search" });
    await docsHeading.scrollIntoViewIfNeeded();
    await expect(docsHeading).toBeVisible();
    const docsSearch = page.getByLabel("Search documentation");
    await docsSearch.scrollIntoViewIfNeeded();
    await expect(docsSearch).toBeVisible();
    const chunkExpandBtn = page.getByRole("button", { name: /Expand docs\/ARCHITECTURE\.md/i });
    await chunkExpandBtn.scrollIntoViewIfNeeded();
    await expect(chunkExpandBtn).toBeVisible();
    await assertNoReflowClipping(page, 320);

    const docsAxe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .analyze();
    expect(docsAxe.violations).toEqual([]);
  });

  test("preserves readability with zero clipping at 200% text resize on desktop (1280x800) and narrow (320x568) viewports", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    for (const viewport of [
      { width: 1280, height: 800 },
      { width: 320, height: 568 },
    ]) {
      await page.setViewportSize(viewport);
      await page.goto("/");
      await page.evaluate(() => {
        document.documentElement.style.fontSize = "200%";
      });

      // Map Room at 200% text resize
      await expect(page.getByRole("main", { name: "Architecture Map Room" })).toBeVisible();
      await assertNoTextResizeClipping(page, viewport.width);

      // Quality Gate Dashboard at 200% text resize
      await page.getByRole("tab", { name: "Quality Gate" }).click();
      await expect(
        page.getByRole("heading", { level: 1, name: "Unified AI Quality Gate" })
      ).toBeVisible();
      await assertNoTextResizeClipping(page, viewport.width);

      // Docs Workspace at 200% text resize
      await page.getByRole("tab", { name: "Docs" }).click();
      await expect(
        page.getByRole("heading", { level: 1, name: "Documentation Search" })
      ).toBeVisible();
      await assertNoTextResizeClipping(page, viewport.width);
    }
  });

  test("reveals SkipLink on first Tab and moves focus to #main-content across Map Room, Quality Gate, and Docs", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const verifySkipLinkForWorkspace = async (workspaceLabel: string) => {
      // Click top-left corner outside interactive controls to reset sequential focus navigation to document start
      await page.mouse.click(1, 1);

      await page.keyboard.press("Tab");
      const skipLink = page.getByRole("link", { name: "Skip to main content" });
      await expect(skipLink).toBeFocused();
      await expect(skipLink).toBeVisible();
      const box = await skipLink.boundingBox();
      expect(box, `${workspaceLabel}: SkipLink should be visible on focus`).not.toBeNull();
      expect(box?.width ?? 0).toBeGreaterThan(80);
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(24);

      await page.keyboard.press("Enter");
      const focusedId = await page.evaluate(() => document.activeElement?.id ?? "");
      expect(focusedId, `${workspaceLabel}: Enter should move focus to #main-content`).toBe(
        "main-content"
      );
    };

    // Map Room
    await expect(page.getByRole("main", { name: "Architecture Map Room" })).toBeVisible();
    await verifySkipLinkForWorkspace("Map Room");

    // Quality Gate
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(
      page.getByRole("main", { name: "Unified AI Quality Gate Dashboard" })
    ).toBeVisible();
    await verifySkipLinkForWorkspace("Quality Gate");

    // Docs
    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(page.getByRole("main", { name: "Documentation Workspace" })).toBeVisible();
    await verifySkipLinkForWorkspace("Docs");
  });

  test("shifts React Flow Controls and legend clear of TreeSidebar with unclipped two-color focus rings", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Open TreeSidebar
    await page.getByRole("button", { name: /Open Code Hierarchy Sidebar/i }).click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    await expect(sidebar).toBeVisible();

    // Wait for inset CSS transition
    await page.waitForTimeout(300);

    const sidebarBox = await sidebar.boundingBox();
    const controls = page.locator(".react-flow__controls");
    const controlsBox = await controls.boundingBox();
    const legend = page.locator(".map-legend-panel");
    const legendBox = await legend.boundingBox();

    expect(sidebarBox).not.toBeNull();
    expect(controlsBox).not.toBeNull();
    expect(legendBox).not.toBeNull();

    if (sidebarBox && controlsBox && legendBox) {
      expect(controlsBox.x).toBeGreaterThanOrEqual(sidebarBox.x + sidebarBox.width);
      expect(legendBox.x).toBeGreaterThanOrEqual(controlsBox.x + controlsBox.width);
    }

    // Verify .react-flow__controls does not clip focus rings with overflow: hidden
    const controlsOverflow = await controls.evaluate((el) => getComputedStyle(el).overflow);
    expect(controlsOverflow).not.toBe("hidden");

    // Focus first React Flow control button via keyboard modality and verify two-color focus ring
    const firstControlBtn = controls.locator(".react-flow__controls-button").first();
    await firstControlBtn.focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Shift+Tab");
    await expect(firstControlBtn).toBeFocused();
    await expectVisibleFocusOutline(firstControlBtn, "React Flow Controls button");

    const ringStyles = await firstControlBtn.evaluate((el) => {
      const style = getComputedStyle(el);
      return {
        outlineWidth: style.outlineWidth,
        outlineColor: style.outlineColor,
        boxShadow: style.boxShadow,
      };
    });
    expect(Number.parseFloat(ringStyles.outlineWidth)).toBeGreaterThanOrEqual(2);
    expect(ringStyles.boxShadow).not.toBe("none");
  });

  test("coordinates FilterPanel and CodeInspectorDrawer with zero overlap at desktop and narrow viewports", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Expand FilterPanel
    const filterChip = page.getByRole("button", { name: /Layout & Filters/i });
    await filterChip.click();
    const filterBody = page.locator(".filter-panel-body");
    await expect(filterBody).toBeVisible();

    // Open CodeInspectorDrawer via the first visible VibeNode inspect button
    const inspectBtn = page.locator(".node-inspect-btn").first();
    await expect(inspectBtn).toBeVisible();
    await inspectBtn.click();
    const inspector = page.getByRole("dialog");
    await expect(inspector).toBeVisible();

    // Wait for right-rail transition
    await page.waitForTimeout(300);

    // On desktop (1280px), both FilterPanel and CodeInspectorDrawer stay open side-by-side without overlap
    await expect(filterBody).toBeVisible();
    const filterBox = await filterBody.boundingBox();
    const inspectorBox = await inspector.boundingBox();
    expect(filterBox).not.toBeNull();
    expect(inspectorBox).not.toBeNull();
    if (filterBox && inspectorBox) {
      expect(filterBox.x + filterBox.width).toBeLessThanOrEqual(inspectorBox.x);
    }

    // Resize to narrower viewport (800x800): FilterPanel automatically collapses to its chip above CodeInspectorDrawer
    await page.setViewportSize({ width: 800, height: 800 });
    await expect(filterBody).toBeHidden();
    const collapsedChip = page.getByRole("button", { name: /Layout & Filters/i });
    await expect(collapsedChip).toBeVisible();

    const chipBox = await collapsedChip.boundingBox();
    const stackedInspectorBox = await inspector.boundingBox();
    expect(chipBox).not.toBeNull();
    expect(stackedInspectorBox).not.toBeNull();
    if (chipBox && stackedInspectorBox) {
      expect(chipBox.y + chipBox.height).toBeLessThanOrEqual(stackedInspectorBox.y);
    }
  });

  test("portals MapHeader workspace dropdown into document.body without clipping and restores focus on Escape", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const workspaceTrigger = page.getByRole("button", { name: /VibeTrace/i });
    await expect(workspaceTrigger).toBeVisible();
    await workspaceTrigger.click();

    const dropdown = page.locator(".vibe-header-project-dropdown");
    await expect(dropdown).toBeVisible();

    // Verify dropdown is portaled outside <header> into document.body
    const portalMeta = await dropdown.evaluate((el) => {
      const header = document.querySelector(".vibe-header");
      const portalWrapper = el.closest(".vibe-disclosure-portal");
      return {
        insideHeader: Boolean(header?.contains(el)),
        insideBodyPortal: Boolean(portalWrapper && portalWrapper.parentElement === document.body),
        zIndex: portalWrapper ? getComputedStyle(portalWrapper).zIndex : "",
      };
    });
    expect(portalMeta.insideHeader).toBe(false);
    expect(portalMeta.insideBodyPortal).toBe(true);
    expect(Number.parseInt(portalMeta.zIndex, 10)).toBeGreaterThanOrEqual(50);

    // Verify dropdown sits cleanly below the trigger without vertical clipping
    const triggerBox = await workspaceTrigger.boundingBox();
    const dropdownBox = await dropdown.boundingBox();
    expect(triggerBox).not.toBeNull();
    expect(dropdownBox).not.toBeNull();
    if (triggerBox && dropdownBox) {
      expect(dropdownBox.y).toBeGreaterThanOrEqual(triggerBox.y + triggerBox.height);
      expect(dropdownBox.height).toBeGreaterThan(40);
    }

    // Pressing Escape closes the portaled dropdown and returns focus to trigger
    await page.keyboard.press("Escape");
    await expect(dropdown).toBeHidden();
    await expect(workspaceTrigger).toBeFocused();
  });

  test("skips obscured React Flow DOM nodes when GPU Turbo is active and reaches keyboard graph navigator", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    const toolsBtn = page.getByRole("button", { name: "Tools", exact: true });
    await toolsBtn.click();
    await page.getByRole("button", { name: "Fast rendering" }).click();
    await page.keyboard.press("Escape");

    // Underlying React Flow viewport must be marked inert while WebGPUCanvas overlays it
    const isViewportInert = await page
      .locator(".react-flow__viewport")
      .evaluate((el) => el.hasAttribute("inert"));
    expect(isViewportInert).toBe(true);

    // Tab forward from Tools button and verify focus never enters .react-flow__viewport
    // and reaches the visible keyboard graph navigator button
    await toolsBtn.focus();
    let reachedNavigator = false;
    for (let i = 0; i < 30; i++) {
      await page.keyboard.press("Tab");
      const focusState = await page.evaluate(() => {
        const active = document.activeElement;
        const viewport = document.querySelector(".react-flow__viewport");
        return {
          inObscuredViewport: Boolean(active && viewport?.contains(active)),
          ariaLabel: active?.getAttribute("aria-label") ?? "",
        };
      });
      expect(
        focusState.inObscuredViewport,
        "Focus must never land on obscured React Flow DOM nodes behind WebGPUCanvas"
      ).toBe(false);
      if (/graph symbol/i.test(focusState.ariaLabel)) {
        reachedNavigator = true;
        break;
      }
    }
    expect(reachedNavigator).toBe(true);
  });
});

async function expectValidAriaReferences(page: Page, contextLabel: string) {
  const dangling = await page.evaluate(() => {
    const issues: Array<{ attr: string; id: string; html: string }> = [];
    for (const attr of ["aria-controls", "aria-describedby"] as const) {
      for (const el of Array.from(document.querySelectorAll<HTMLElement>(`[${attr}]`))) {
        const raw = (el.getAttribute(attr) || "").trim();
        if (!raw) continue;
        for (const id of raw.split(/\s+/)) {
          if (!document.getElementById(id)) {
            issues.push({
              attr,
              id,
              html: el.outerHTML.slice(0, 160),
            });
          }
        }
      }
    }
    return issues;
  });

  expect(
    dangling,
    `Expected zero dangling aria-controls/aria-describedby references in ${contextLabel}, found:\n${JSON.stringify(dangling, null, 2)}`
  ).toEqual([]);
}

async function expectNoLabelContentNameMismatch(page: Page, contextLabel: string) {
  const results = await new AxeBuilder({ page })
    .withRules(["label-content-name-mismatch"])
    .analyze();
  expect(
    results.violations,
    `Expected zero label-content-name-mismatch violations in ${contextLabel}, found:\n${JSON.stringify(
      results.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => ({
          target: n.target,
          html: n.html,
          failureSummary: n.failureSummary,
        })),
      })),
      null,
      2
    )}`
  ).toEqual([]);
}

test.describe("WCAG 2.2 ARIA references and visible-first button labels", () => {
  test("verifies zero label-content-name-mismatch, valid aria-controls/aria-describedby, no Project Workspace aria-haspopup, and visible-first button names across Map Room, Quality Gate, and Docs", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // 1. Map Room default: only active tab has aria-controls; Project Workspace has no aria-haspopup
    const mapTab = page.getByRole("tab", { name: "Map Room" });
    const gateTab = page.getByRole("tab", { name: "Quality Gate" });
    const docsTab = page.getByRole("tab", { name: "Docs" });
    await expect(mapTab).toHaveAttribute("aria-controls", "workspace-panel-map");
    await expect(gateTab).not.toHaveAttribute("aria-controls");
    await expect(docsTab).not.toHaveAttribute("aria-controls");

    const projectBtn = page.getByRole("button", { name: /VibeTrace/i });
    await expect(projectBtn).not.toHaveAttribute("aria-haspopup");
    await expect(projectBtn).not.toHaveAttribute("aria-controls");
    await expectValidAriaReferences(page, "Map Room (default)");
    await expectNoLabelContentNameMismatch(page, "Map Room (default)");

    // Open Project Workspace disclosure -> aria-controls resolves to mounted panel
    await projectBtn.click();
    await expect(projectBtn).toHaveAttribute("aria-expanded", "true");
    await expect(projectBtn).toHaveAttribute("aria-controls");
    await expectValidAriaReferences(page, "Map Room (Project Workspace open)");
    await page.keyboard.press("Escape");
    await expect(projectBtn).not.toHaveAttribute("aria-controls");

    // 2. WebGPUCanvas tooltip linkage via aria-describedby
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: "Fast rendering" }).click();
    await page.keyboard.press("Escape");
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await expect(navigatorBtn).not.toHaveAttribute("aria-describedby");

    await navigatorBtn.focus();
    const tooltip = page.getByRole("tooltip");
    await expect(tooltip).toBeVisible();
    const tooltipId = await tooltip.getAttribute("id");
    expect(tooltipId).toBeTruthy();
    await expect(navigatorBtn).toHaveAttribute("aria-describedby", tooltipId!);
    await expectValidAriaReferences(page, "Map Room (WebGPUCanvas tooltip visible)");

    await page.keyboard.press("Escape");
    await expect(tooltip).toHaveCount(0);
    await expect(navigatorBtn).not.toHaveAttribute("aria-describedby");

    // 3. CodeInspectorDrawer open: zero label-content-name-mismatch, visible-first edge & Focus/Reveal labels
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();
    await expectValidAriaReferences(page, "Map Room (CodeInspectorDrawer Code tab)");
    await expectNoLabelContentNameMismatch(page, "Map Room (CodeInspectorDrawer Code tab)");

    await dialog.getByRole("tab", { name: /Connections/i }).click();
    await expect(
      dialog.getByRole("button", {
        name: "L22: Inspect routes edge from get_graph to App",
        exact: true,
      })
    ).toBeVisible();
    await expect(
      dialog.getByRole("button", {
        name: "L80: Inspect calls edge from App to CodeInspectorDrawer",
        exact: true,
      })
    ).toBeVisible();
    await expect(
      dialog.getByRole("button", { name: /^(Focus|\+ Reveal) get_graph$/ })
    ).toBeVisible();
    await expect(
      dialog.getByRole("button", { name: /^(Focus|\+ Reveal) CodeInspectorDrawer$/ })
    ).toBeVisible();

    await expectValidAriaReferences(page, "Map Room (CodeInspectorDrawer Connections tab)");
    await expectNoLabelContentNameMismatch(page, "Map Room (CodeInspectorDrawer Connections tab)");
    await dialog.getByRole("button", { name: "Close code inspector" }).click();

    // 4. Quality Gate workspace: active tab aria-controls + visible-first repeated button labels
    await gateTab.click();
    await expect(gateTab).toHaveAttribute("aria-controls", "workspace-panel-dashboard");
    await expect(mapTab).not.toHaveAttribute("aria-controls");
    await expect(docsTab).not.toHaveAttribute("aria-controls");

    await expect(
      page.getByRole("button", { name: "Inspect on Map: App", exact: true })
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Inspect on Map: CodeInspectorDrawer", exact: true })
    ).toBeVisible();
    await expectValidAriaReferences(page, "Quality Gate (Coverage tab)");
    await expectNoLabelContentNameMismatch(page, "Quality Gate (Coverage tab)");

    await page.getByRole("tab", { name: /Architectural Splits/i }).click();
    await expect(page.getByRole("button", { name: "Approve Baseline", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Map", exact: true })).toBeVisible();
    await expectValidAriaReferences(page, "Quality Gate (Splits tab)");
    await expectNoLabelContentNameMismatch(page, "Quality Gate (Splits tab)");

    await page.getByRole("tab", { name: /Security, IaC & Secrets/i }).click();
    await expect(
      page.getByRole("button", { name: "Approve Exception", exact: true })
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Map", exact: true })).toBeVisible();
    await expectValidAriaReferences(page, "Quality Gate (Security tab)");
    await expectNoLabelContentNameMismatch(page, "Quality Gate (Security tab)");

    // 5. Docs workspace: visible-first CatalogCard Refresh label + valid ARIA references
    await docsTab.click();
    await expect(docsTab).toHaveAttribute("aria-controls", "workspace-panel-docs");
    await expect(mapTab).not.toHaveAttribute("aria-controls");
    await expect(gateTab).not.toHaveAttribute("aria-controls");

    await expect(
      page.getByRole("button", { name: "Refresh architecture", exact: true })
    ).toBeVisible();
    await expectValidAriaReferences(page, "Docs workspace");
    await expectNoLabelContentNameMismatch(page, "Docs workspace");
  });

  test("verifies CallerGuardBadge renders non-interactive status for 0 callers and interactive Disclosure for >0 callers", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.route("**/api/vibe/guard**", async (route) => {
      await route.fulfill({
        json: {
          found: true,
          symbol: "App",
          total_callers: 0,
          callers: [],
          safety_advisory: "Safe",
        },
      });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: "Fast rendering" }).click();
    await page.keyboard.press("Escape");
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("tab", { name: /Connections/i }).click();
    await expect(dialog.getByText("Caller Guard: 0 Callers (Safe)")).toBeVisible();
    await expect(dialog.getByRole("button", { name: /Caller Guard:/i })).toHaveCount(0);
    await expectValidAriaReferences(page, "CodeInspectorDrawer (0 callers)");
  });

  test("verifies ScrollRegion and scrollable AccessibleTabPanel keyboard scrolling, inset focus ring, and zero scrollable-region-focusable violations", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    // Override mocks with overflowing lists/content so all six scroll containers genuinely overflow
    await page.route("**/api/project**", async (route) => {
      await route.fulfill({
        json: {
          project_name: "VibeTrace",
          is_federated: true,
          member_count: 14,
          storage: "sqlite",
          cross_repo_link_count: 8,
          members: Array.from({ length: 14 }, (_, i) => ({
            name: `member-service-${i + 1}`,
            exists: true,
            node_count: 42 + i,
          })),
        },
      });
    });

    await page.route("**/api/source**", async (route) => {
      const longLines = Array.from(
        { length: 80 },
        (_, i) => `${i + 1}: export const line_${i + 1} = "source slice content ${i + 1}";`
      ).join("\n");
      await route.fulfill({
        json: {
          file_path: "src/web/src/App.tsx",
          start_line: 1,
          end_line: 80,
          source_code: longLines,
        },
      });
    });

    await page.route("**/api/vibe/guard**", async (route) => {
      await route.fulfill({
        json: {
          found: true,
          symbol: "App",
          total_callers: 12,
          callers: Array.from({ length: 12 }, (_, i) => ({
            caller_name: `caller_fn_${i + 1}`,
            caller_file: `src/caller_${i + 1}.ts`,
            call_line: 10 + i,
            call_snippet: `App(${i + 1})`,
          })),
          safety_advisory: "12 callers",
        },
      });
    });

    await page.route("**/api/splits/audit**", async (route) => {
      await route.fulfill({
        json: {
          total_splits: 1,
          approved_count: 0,
          modified_count: 0,
          new_unapproved_count: 1,
          splits: [
            {
              node_id: "node-app",
              symbol: "App",
              qualified_name: "src.App",
              file_path: "src/web/src/App.tsx",
              start_line: 31,
              end_line: 120,
              code_hash: "abcdef1234567890",
              branches_count: 10,
              branches: Array.from({ length: 10 }, (_, i) => ({
                target_name: `DispatchTarget${i + 1}`,
                target_file: `src/target_${i + 1}.ts`,
                relation_type: "calls",
                call_line: 20 + i,
              })),
              status: "NEW_UNAPPROVED",
            },
          ],
        },
      });
    });

    await page.route("**/api/review**", async (route) => {
      await route.fulfill({
        json: {
          passed: false,
          scope: "changed",
          changed_files: ["src/web/src/App.tsx"],
          unapproved_security_count: 0,
          modified_security_count: 0,
          total_security_count: 0,
          new_splits_count: 0,
          modified_splits_count: 0,
          total_splits_count: 0,
          approved_splits_count: 0,
          modified_symbols_with_callers: 0,
          coverage_gate: {
            passed: true,
            enforced: true,
            threshold_pct: 80,
            ast_symbol_coverage_pct: 90,
            effective_coverage_pct: 90,
            total_target_symbols: 10,
            tested_symbols_count: 9,
            coverage_source: "ast_call_graph",
            untested_symbols: [],
          },
          all_splits: [],
          all_security_findings: [],
          actions_required: Array.from(
            { length: 24 },
            (_, i) => `Remediation step ${i + 1}: add unit coverage for critical path ${i + 1}`
          ),
        },
      });
    });

    await page.route("**/api/docs/search**", async (route) => {
      await route.fulfill({
        json: [
          {
            id: "chunk-long",
            scope: "local",
            catalog: "architecture",
            score: 0.96,
            file_path: "docs/ARCHITECTURE.md",
            start_line: 1,
            end_line: 120,
            heading_path: "Architecture > Scroll Regions",
            content: Array.from(
              { length: 40 },
              (_, i) => `Paragraph ${i + 1}: Detailed architecture documentation content.`
            ).join("\n"),
            match_sources: ["semantic"],
          },
        ],
      });
    });

    const assertKeyboardScrollable = async (locator: Locator, label: string) => {
      await expect(locator).toBeVisible();
      await expect(locator).toHaveAttribute("tabindex", "0");
      // Enter keyboard modality so Chromium applies :focus-visible
      await page.keyboard.press("Tab");
      await locator.focus();
      await expect(locator).toBeFocused();

      const before = await locator.evaluate((el) => ({
        scrollTop: el.scrollTop,
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
        focusVisible: el.matches(":focus-visible"),
        outlineOffset: getComputedStyle(el).outlineOffset,
      }));
      expect(before.scrollHeight, `${label} should overflow vertically`).toBeGreaterThan(
        before.clientHeight
      );
      expect(before.focusVisible, `${label} should match :focus-visible`).toBe(true);
      expect(before.outlineOffset, `${label} should use inset focus outline`).toBe("-2px");

      await page.keyboard.press("PageDown");
      await expect
        .poll(() => locator.evaluate((el) => el.scrollTop), {
          message: `${label} should scroll via keyboard PageDown`,
        })
        .toBeGreaterThan(before.scrollTop);
    };

    const assertNoScrollableRegionViolations = async (viewName: string) => {
      const results = await new AxeBuilder({ page })
        .withRules(["scrollable-region-focusable"])
        .analyze();
      expect(results.violations, `scrollable-region-focusable violations in ${viewName}`).toEqual(
        []
      );
    };

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // 1. MapHeader federated member repositories ScrollRegion
    const projectBtn = page.getByRole("button", { name: /VibeTrace/i });
    await projectBtn.click();
    const reposRegion = page.getByRole("region", { name: "Federated member repositories" });
    await assertKeyboardScrollable(reposRegion, "MapHeader federated repos");
    await assertNoScrollableRegionViolations("MapHeader project dropdown");
    await page.keyboard.press("Escape");

    // 2. CodeInspectorDrawer source viewer + CallerGuardBadge + SplitAuditCard ScrollRegions
    await page.getByRole("button", { name: "Inspect src.App (function)" }).click();
    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();

    const sourceRegion = dialog.getByRole("region", { name: "Source code preview" });
    await assertKeyboardScrollable(sourceRegion, "CodeInspectorDrawer source preview");

    await dialog.getByRole("button", { name: /Caller Guard: 12 Callers/i }).click();
    const callerRegion = dialog.getByRole("region", { name: "Caller sites for App" });
    await assertKeyboardScrollable(callerRegion, "CallerGuardBadge caller sites");

    await dialog.getByRole("button", { name: /Split: 10 Routes/i }).click();
    const splitRegion = dialog.getByRole("region", { name: "Dispatch targets for App" });
    await assertKeyboardScrollable(splitRegion, "SplitAuditCard dispatch targets");

    await assertNoScrollableRegionViolations("CodeInspectorDrawer");
    await page.keyboard.press("Escape");

    // 3. DashboardTriageTables scrollable AccessibleTabPanel (AI Remediation Checklist)
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    const checklistTab = page.getByRole("tab", { name: /AI Remediation Checklist/i });
    await checklistTab.click();
    const checklistPanel = page.getByRole("tabpanel", { name: /AI Remediation Checklist/i });
    await expect(checklistPanel).toHaveAttribute("tabindex", "0");
    await expect(checklistPanel).toHaveClass(/vibe-scroll-region/);
    await assertNoScrollableRegionViolations("DashboardTriageTables checklist");

    // 4. Docs Workspace DocChunkCard ScrollRegion
    await page.getByRole("tab", { name: "Docs" }).click();
    const expandChunkBtn = page.getByRole("button", { name: /Expand docs\/ARCHITECTURE\.md/i });
    await expandChunkBtn.click();
    const docChunkRegion = page.getByRole("region", { name: "Content for docs/ARCHITECTURE.md" });
    await assertKeyboardScrollable(docChunkRegion, "DocChunkCard content");
    await assertNoScrollableRegionViolations("Docs Workspace");
  });

  test("verifies TracePathBar split-point pills and VibeNode metadata Disclosure popovers open via Enter/Space and dismiss via Escape", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    const longDecorator = "requires_admin_permission";
    const longSignature =
      "def handle_architecture_dispatch(request: Request, graph: GraphContext) -> DispatchResult:";

    await page.route("**/api/graph**", async (route) => {
      await route.fulfill({
        json: {
          nodes: [
            {
              id: "node-app",
              name: "App",
              qualified_name: "src.App",
              kind: "function",
              file_path: "src/web/src/App.tsx",
              start_line: 31,
              end_line: 120,
              decorators: `${longDecorator},cache`,
              signature: longSignature,
              docstring: "Root application component.",
            },
            {
              id: "node-drawer",
              name: "CodeInspectorDrawer",
              qualified_name: "src.CodeInspectorDrawer",
              kind: "function",
              file_path: "src/web/src/features/map-room/components/CodeInspectorDrawer.tsx",
              start_line: 34,
              end_line: 140,
              signature: "def ping() -> bool:",
              docstring: "Displays code details.",
            },
          ],
          edges: [
            {
              from_node_id: "node-app",
              to_node_id: "node-drawer",
              relation_type: "calls",
              call_line: 80,
            },
          ],
        },
      });
    });

    await page.route("**/api/trace**", async (route) => {
      await route.fulfill({
        json: {
          found: true,
          from_symbol: "src.App",
          to_symbol: "src.CodeInspectorDrawer",
          node_ids: ["node-app", "node-drawer"],
          activeRouteIndex: 0,
          hops: [
            {
              step_index: 1,
              from_node: mockNodes[0],
              to_node: mockNodes[1],
              call_line: 80,
            },
          ],
          paths: [
            [
              {
                step_index: 1,
                from_node: mockNodes[0],
                to_node: mockNodes[1],
                call_line: 80,
              },
            ],
          ],
          split_points: [
            {
              node_id: "node-app",
              symbol_name: "src.App",
              total_outgoing_branches: 3,
              branch_names: ["branch_alpha", "branch_beta", "branch_gamma"],
            },
          ],
        },
      });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // 1. VibeNode truncated decorator Disclosure: Enter opens full decorator, Escape dismisses & restores focus
    const decoratorBtn = page.getByRole("button", { name: /@requires_a\.\./i });
    await expect(decoratorBtn).toBeVisible();
    await expect(decoratorBtn).toHaveClass(/nodrag/);
    await expect(decoratorBtn).toHaveClass(/nopan/);
    await expect(decoratorBtn).not.toHaveAttribute("title");
    await decoratorBtn.focus();
    await page.keyboard.press("Enter");
    await expect(decoratorBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByText(`@${longDecorator}`)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(decoratorBtn).toHaveAttribute("aria-expanded", "false");
    await expect(decoratorBtn).toBeFocused();

    // 2. VibeNode truncated signature Disclosure: Space opens full signature, Escape dismisses & restores focus
    const sigBtn = page.getByRole("button", { name: /def handle_architecture_dispatch/i });
    await expect(sigBtn).toBeVisible();
    await expect(sigBtn).toHaveClass(/nodrag/);
    await expect(sigBtn).toHaveClass(/nopan/);
    await expect(sigBtn).not.toHaveAttribute("title");
    await sigBtn.focus();
    await page.keyboard.press("Space");
    await expect(sigBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByText(longSignature)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sigBtn).toHaveAttribute("aria-expanded", "false");
    await expect(sigBtn).toBeFocused();

    // 3. TracePathBar split-point pill Disclosure: Enter opens branch list, Escape closes ONLY the popover (keeps TracePathBar open)
    const tracepathTrigger = page.getByRole("button", { name: "Tracepath" });
    await tracepathTrigger.click();
    await page.getByLabel("From symbol").fill("src.App");
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();

    const splitPillBtn = page.getByRole("button", { name: /src\.App \(3 calls\)/i });
    await expect(splitPillBtn).toBeVisible();
    await expect(splitPillBtn).not.toHaveAttribute("title");
    await splitPillBtn.focus();
    await page.keyboard.press("Enter");
    await expect(splitPillBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByText("branch_alpha")).toBeVisible();
    await expect(page.getByText("branch_beta")).toBeVisible();
    await expect(page.getByText("branch_gamma")).toBeVisible();

    // Pressing Escape dismisses the split-point popover without collapsing TracePathBar
    await page.keyboard.press("Escape");
    await expect(splitPillBtn).toHaveAttribute("aria-expanded", "false");
    await expect(splitPillBtn).toBeFocused();

    // 4. VibeNode split badge (now present from activeTrace split_points): Space opens branch list, Escape dismisses
    const nodeSplitBtn = page.getByRole("button", { name: /3 branching paths for src\.App/i });
    await expect(nodeSplitBtn).toBeVisible();
    await expect(nodeSplitBtn).toHaveClass(/nodrag/);
    await expect(nodeSplitBtn).toHaveClass(/nopan/);
    await expect(nodeSplitBtn).not.toHaveAttribute("title");
    await nodeSplitBtn.focus();
    await page.keyboard.press("Space");
    await expect(nodeSplitBtn).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByText("Branching Point (3 paths)")).toBeVisible();
    await expect(page.getByText("branch_alpha")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(nodeSplitBtn).toHaveAttribute("aria-expanded", "false");
    await expect(nodeSplitBtn).toBeFocused();
  });

  test("verifies dynamic document titles, semantic landmarks/headings/lists/fieldsets, and breadcrumbs (WCAG 2.2 SC 1.3.1 & 2.4.2)", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // 1. Dynamic document title across workspace tabs
    await expect(page).toHaveTitle("VibeTrace: Map Room");

    // 2. FilterPanel native fieldset + legend groupings
    await page.getByRole("button", { name: /Layout & Filters/i }).click();
    await expect(page.getByRole("group", { name: "Symbols" })).toBeVisible();
    await expect(page.getByRole("group", { name: "Connections" })).toBeVisible();
    await expect(page.locator("fieldset legend", { hasText: "Symbols" })).toHaveCount(1);
    await expect(page.locator("fieldset legend", { hasText: "Connections" })).toHaveCount(1);
    await page.getByRole("button", { name: "Hide" }).click();

    // 3. Select a downstream node (node-drawer) to populate breadcrumbs and CodeInspectorDrawer
    await page.getByRole("button", { name: "Inspect src.CodeInspectorDrawer (function)" }).click();

    // CodeInspectorDrawer: h3 Connections, h4 Incoming Callers / Outgoing Callees, ul/li lists
    const dialog = page.getByRole("dialog", { name: "src.CodeInspectorDrawer" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("heading", { level: 3, name: /Connections/i })).toBeVisible();
    await expect(
      dialog.getByRole("heading", { level: 4, name: /Incoming Callers/i })
    ).toBeVisible();
    await expect(
      dialog.getByRole("heading", { level: 4, name: /Outgoing Callees/i })
    ).toBeVisible();
    const incomingList = dialog.getByRole("list", { name: "Incoming callers" });
    await expect(incomingList).toBeVisible();
    await expect(incomingList.getByRole("listitem")).toHaveCount(1);

    // MapHeader: Active branch breadcrumbs inside <nav><ol> with aria-current="location"
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    const breadcrumbNav = page.getByRole("navigation", { name: "Active branch breadcrumbs" });
    await expect(breadcrumbNav).toBeVisible();
    const breadcrumbList = breadcrumbNav.locator("ol");
    await expect(breadcrumbList).toHaveCount(1);
    await expect(
      breadcrumbNav.locator('button[aria-current="location"]', { hasText: "CodeInspectorDrawer" })
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await dialog.getByRole("button", { name: "Close code inspector" }).click();

    // 4. DashboardView: dynamic title, labeled KPI section, four h2 headings, and semantic triage lists
    await page.getByRole("tab", { name: "Quality Gate" }).click();
    await expect(page).toHaveTitle("VibeTrace: Quality Gate Dashboard");

    const kpiSection = page.locator('section[aria-label="Quality Gate KPIs"]');
    await expect(kpiSection).toBeVisible();
    await expect(kpiSection.getByRole("heading", { level: 2 })).toHaveCount(4);

    // Untested Symbols tab list + h3 headings
    const untestedList = page.getByRole("list", { name: "Untested symbols" });
    await expect(untestedList).toBeVisible();
    await expect(untestedList.getByRole("listitem")).toHaveCount(2);
    await expect(untestedList.getByRole("heading", { level: 3 })).toHaveCount(2);

    // Architectural Splits tab list + h3 headings
    await page.getByRole("tab", { name: /Architectural Splits/i }).click();
    const splitsList = page.getByRole("list", { name: "Architectural splits" });
    await expect(splitsList).toBeVisible();
    await expect(splitsList.getByRole("listitem")).toHaveCount(1);
    await expect(splitsList.getByRole("heading", { level: 3, name: "src.App" })).toBeVisible();

    // Security tab list + h3 headings
    await page.getByRole("tab", { name: /Security, IaC & Secrets/i }).click();
    const securityList = page.getByRole("list", { name: "Security findings" });
    await expect(securityList).toBeVisible();
    await expect(securityList.getByRole("listitem")).toHaveCount(1);
    await expect(
      securityList.getByRole("heading", { level: 3, name: "Example Vulnerability" })
    ).toBeVisible();

    // Checklist tab list + h3 headings
    await page.getByRole("tab", { name: /AI Remediation Checklist/i }).click();
    const checklistList = page.getByRole("list", { name: "AI remediation checklist" });
    await expect(checklistList).toBeVisible();
    await expect(checklistList.getByRole("listitem")).toHaveCount(1);
    await expect(
      checklistList.getByRole("heading", { level: 3, name: "Add unit tests for App" })
    ).toBeVisible();

    const dashboardAxe = await new AxeBuilder({ page })
      .withRules(["list", "listitem", "heading-order", "landmark-unique"])
      .analyze();
    expect(dashboardAxe.violations).toEqual([]);

    // 5. DocsWorkspaceView: dynamic title, labeled complementary landmark, and semantic ul/li lists
    await page.getByRole("tab", { name: "Docs" }).click();
    await expect(page).toHaveTitle("VibeTrace: Docs Workspace");

    const catalogsAside = page.getByRole("complementary", { name: /Doc Libraries/i });
    await expect(catalogsAside).toBeVisible();
    const catalogsHeading = catalogsAside.getByRole("heading", {
      level: 2,
      name: /Doc Libraries \(1\)/i,
    });
    await expect(catalogsHeading).toBeVisible();
    const catalogsHeadingId = await catalogsHeading.getAttribute("id");
    expect(catalogsHeadingId).toBeTruthy();
    await expect(catalogsAside).toHaveAttribute("aria-labelledby", catalogsHeadingId!);

    await expect(catalogsAside.getByRole("list").getByRole("listitem")).toHaveCount(1);
    const searchResultsList = page.getByRole("list", { name: "Documentation search results" });
    await expect(searchResultsList).toBeVisible();
    await expect(searchResultsList.getByRole("listitem")).toHaveCount(1);

    const docsAxe = await new AxeBuilder({ page })
      .withRules(["list", "listitem", "heading-order", "landmark-unique"])
      .analyze();
    expect(docsAxe.violations).toEqual([]);

    // Switching back to Map Room restores Map Room title
    await page.getByRole("tab", { name: "Map Room" }).click();
    await expect(page).toHaveTitle("VibeTrace: Map Room");
  });

  test("verifies WebGPUCanvas Pause/Resume trace animation control and prefers-reduced-motion (WCAG 2.2 SC 2.2.2)", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Start an active trace
    await page.getByRole("button", { name: "Tracepath" }).click();
    await page.getByLabel("From symbol").fill("src.App");
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();
    await expect(page.getByRole("button", { name: "Clear tracepath" })).toBeVisible();

    // Enable GPU Turbo mode via Tools popover
    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    await page.keyboard.press("Escape");

    const gpuCanvas = page.locator("canvas[role='img']");
    await expect(gpuCanvas).toHaveAttribute("data-animation-paused", "false");

    const pauseToggle = page.getByRole("button", { name: "Pause Trace Animation" });
    await expect(pauseToggle).toBeVisible();
    await expect(pauseToggle).toHaveAttribute("aria-pressed", "false");

    // Keyboard activate Pause Trace Animation
    await pauseToggle.focus();
    await page.keyboard.press("Enter");

    const resumeToggle = page.getByRole("button", { name: "Resume Trace Animation" });
    await expect(resumeToggle).toBeVisible();
    await expect(resumeToggle).toHaveAttribute("aria-pressed", "true");
    await expect(gpuCanvas).toHaveAttribute("data-animation-paused", "true");

    // Resume via Space key
    await page.keyboard.press("Space");
    await expect(pauseToggle).toBeVisible();
    await expect(pauseToggle).toHaveAttribute("aria-pressed", "false");
    await expect(gpuCanvas).toHaveAttribute("data-animation-paused", "false");

    // Emulate prefers-reduced-motion: reduce -> automatically pauses
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(resumeToggle).toBeVisible();
    await expect(resumeToggle).toHaveAttribute("aria-pressed", "true");
    await expect(gpuCanvas).toHaveAttribute("data-animation-paused", "true");
  });
});
