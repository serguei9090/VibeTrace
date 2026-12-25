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
    await expect(page.getByRole("heading", { level: 1, name: "Documentation RAG" })).toBeVisible();
    await expect(page.getByRole("tabpanel", { name: "Docs" })).toBeVisible();

    // Verify Docs search label, scope toggles, and DocChunkCard disclosure
    const docsSearch = page.getByLabel("Search documentation");
    await expect(docsSearch).toBeVisible();
    const allScopeBtn = page.getByRole("button", { name: "ALL", exact: true });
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

    // MapHeader: View mode toggles, Follow AI Agent, GPU Turbo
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

    // TreeSidebar: Open via IconButton, verify filter label, kind chips, tree disclosures, row IconButtons
    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    const isPressed = await sidebarToggle.getAttribute("aria-pressed");
    if (isPressed !== "true") {
      await sidebarToggle.click();
    }
    await expect(page.getByRole("button", { name: "Close Hierarchy Sidebar" })).toBeVisible();
    const treeFilter = page.getByLabel("Filter files or symbols");
    await treeFilter.fill("App");
    await expect(page.getByRole("button", { name: "Clear hierarchy filter" })).toBeVisible();
    await page.getByRole("button", { name: "Clear hierarchy filter" }).click();

    await expect(page.getByRole("button", { name: "All", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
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

    // TracePathBar: labeled select, From/To inputs, Trace, Save bookmark, cancel IconButton, route toggles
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

    // WebGPUCanvas: Enable GPU Turbo, verify role="img" + aria-label, keyboard-select node -> opens CodeInspectorDrawer
    await gpuToggle.click();
    await expect(page.getByRole("button", { name: /GPU \(/i })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    const gpuCanvas = page.locator("canvas[role='img']");
    await expect(gpuCanvas).toHaveAttribute("aria-label", /Interactive architecture graph canvas/i);

    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("ArrowRight");
    await expect(navigatorBtn).toHaveAttribute("aria-label", /Graph symbol 2 of 3/i);
    await page.keyboard.press("Home");
    await expect(navigatorBtn).toHaveAttribute("aria-label", /Graph symbol 1 of 3: App/i);
    await page.keyboard.press("Enter");

    // CodeInspectorDrawer: named close IconButton, CallerGuardBadge, SplitAuditCard disclosure & rationale input, Escape closes drawer
    const closeInspector = page.getByRole("button", { name: "Close code inspector" });
    await expect(closeInspector).toBeVisible();

    const callerGuardBtn = page.getByRole("button", { name: /Caller Guard:/i });
    await expect(callerGuardBtn).toHaveAttribute("aria-expanded", "false");
    await callerGuardBtn.click();
    await expect(callerGuardBtn).toHaveAttribute("aria-expanded", "true");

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
    const controlsId = await sidebarToggle.getAttribute("aria-controls");
    expect(controlsId).toBeTruthy();

    // Open via keyboard (Enter)
    await sidebarToggle.focus();
    await page.keyboard.press("Enter");

    await expect(sidebarToggle).toHaveAttribute("aria-expanded", "true");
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

    // Enable GPU Turbo to use keyboard symbol navigator trigger
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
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

    // Open inner Disclosure (CallerGuardBadge) -> Escape closes only the disclosure, not the drawer
    const callerGuardBtn = dialog.getByRole("button", { name: /Caller Guard:/i });
    await callerGuardBtn.click();
    await expect(callerGuardBtn).toHaveAttribute("aria-expanded", "true");
    await callerGuardBtn.focus();
    await page.keyboard.press("Escape");
    await expect(callerGuardBtn).toHaveAttribute("aria-expanded", "false");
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

    const treeFilter = sidebar.getByLabel("Filter files or symbols");
    await treeFilter.focus();
    await expect(treeFilter).toBeFocused();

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
      dialog.getByRole("button", { name: "Inspect calls edge from Caller6 to App at line 20" })
    ).toBeVisible();

    const showAllCalleesBtn = dialog.getByRole("button", { name: /Show all 8 callees/i });
    await expect(showAllCalleesBtn).toHaveAttribute("aria-expanded", "false");
    await showAllCalleesBtn.focus();
    await page.keyboard.press("Space");
    await expect(dialog.getByRole("button", { name: "Show fewer callees" })).toHaveAttribute(
      "aria-expanded",
      "true"
    );

    // Activate outgoing call-site edge button via keyboard (Enter)
    const callee7EdgeBtn = dialog.getByRole("button", {
      name: "Inspect calls edge from App to Callee7 at line 46",
    });
    await expect(callee7EdgeBtn).toBeVisible();
    await callee7EdgeBtn.focus();
    await page.keyboard.press("Enter");

    // Edge summary banner appears and line 46 is highlighted in source view
    await expect(dialog).toContainText("Edge: src.App → [calls] src.Callee7 at Line 46");
    const highlightedLine46 = dialog.locator('[data-line-number="46"][data-highlighted="true"]');
    await expect(highlightedLine46).toBeVisible();
    await expect(highlightedLine46).toContainText("Callee7()");

    // Activate incoming caller edge button via keyboard (Space) -> switches to caller source and highlights line 22
    const incomingEdgeBtn = dialog.getByRole("button", {
      name: "Inspect routes edge from get_graph to App at line 22",
    });
    await incomingEdgeBtn.focus();
    await page.keyboard.press("Space");

    const callerDialog = page.getByRole("dialog", { name: "api.get_graph" });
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

    // Enable WebGPU Turbo mode
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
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

    // Move pointer away to clear hover state, then re-hover the node -> tooltip shows again
    await page.mouse.move(10, 10);
    await page.waitForTimeout(250);
    await page.mouse.move(nodeScreenX, nodeScreenY);
    await expect(tooltip).toBeVisible();

    // Move pointer off the node onto empty canvas -> hides after 150ms hover bridge
    await page.mouse.move(10, 10);
    await page.waitForTimeout(250);
    await expect(tooltip).toHaveCount(0);
  });
});

async function expectNoColorContrastViolations(page: Page, contextLabel: string) {
  const results = await new AxeBuilder({ page }).withRules(["color-contrast"]).analyze();
  expect(
    results.violations,
    `Expected zero color-contrast violations in ${contextLabel}, found:\n${JSON.stringify(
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
    await page.getByLabel("From symbol").fill("src.App");
    await page.getByLabel("To symbol").fill("src.CodeInspectorDrawer");
    await page.getByRole("button", { name: "Trace", exact: true }).click();
    await expect(page.getByRole("button", { name: /Route 1/i })).toBeVisible();
    await expectNoColorContrastViolations(page, "Map Room (Trace Route 1)");

    await page.getByRole("button", { name: /Route 2/i }).click();
    await expectNoColorContrastViolations(page, "Map Room (Trace Route 2)");
    await page.getByRole("button", { name: "Clear tracepath" }).click();

    // 3. Code Inspector Drawer with Split, Security, and Quality audit cards
    const gpuToggle = page.getByRole("button", { name: /GPU Turbo/i });
    await gpuToggle.click();
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    await expect(page.getByRole("button", { name: "Close code inspector" })).toBeVisible();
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
    await expect(page.getByRole("heading", { level: 1, name: "Documentation RAG" })).toBeVisible();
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
      const gpuToggle = page.getByRole("button", { name: /GPU Turbo/i });
      if ((await gpuToggle.count()) > 0) {
        await gpuToggle.click();
      }
      const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
      await navigatorBtn.focus();
      await page.keyboard.press("Enter");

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

    // AgentRadarBadge mounts a pre-mounted polite status region next to Follow AI Agent
    const followAgentBtn = page.getByRole("button", { name: "Follow AI Agent" });
    const radarStatus = followAgentBtn.locator("xpath=following-sibling::span[@role='status']");
    await expect(radarStatus).toHaveCount(1);
    await expect(radarStatus).toHaveAttribute("aria-live", "polite");
    await expect(radarStatus).toHaveAttribute("aria-atomic", "true");

    // WebGPUCanvas keyboard navigation announces via root polite announcer (no duplicate local live region)
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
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
    const treeFilter = page.getByLabel("Filter files or symbols");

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
    await treeFilter.fill("A");
    await page.waitForTimeout(50);
    await treeFilter.fill("Ap");
    await page.waitForTimeout(50);
    await treeFilter.fill("App");

    await expect(politeAnnouncer).toHaveText("1 symbol shown in Code Hierarchy");
    const announcements = await page.evaluate(
      () => (window as unknown as { __announcements: string[] }).__announcements
    );
    expect(announcements).toEqual(["1 symbol shown in Code Hierarchy"]);

    // Non-matching filter shows polite empty-state StatusRegion
    await treeFilter.fill("nonexistent_symbol_xyz");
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
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    // Polite loading StatusRegions in CodeInspectorDrawer and CallerGuardBadge
    const sourceLoading = page
      .locator('[role="status"]')
      .filter({ hasText: "Loading source slice..." });
    await expect(sourceLoading).toBeVisible();
    await expect(sourceLoading).toHaveAttribute("aria-live", "polite");

    const guardLoading = page
      .locator('[role="status"]')
      .filter({ hasText: "Checking caller guard..." });
    await expect(guardLoading).toBeVisible();
    await expect(guardLoading).toHaveAttribute("aria-live", "polite");

    // Release guard & source -> assertive role="alert" for source error
    releaseGuard();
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
    const dashboardAlert = page.locator('[role="alert"]').filter({
      hasText: "Request failed with status code 500",
    });
    await expect(dashboardAlert).toBeVisible();
    await expect(dashboardAlert).toHaveAttribute("aria-live", "assertive");
    await expect(dashboardAlert).toHaveAttribute("aria-atomic", "true");

    // Docs workspace: polite catalog loading status and empty search status
    await page.getByRole("tab", { name: "Docs" }).click();
    const catalogsLoading = page.locator('[role="status"]').filter({
      hasText: "Loading catalogs...",
    });
    await expect(catalogsLoading).toBeVisible();
    await expect(catalogsLoading).toHaveAttribute("aria-live", "polite");

    releaseCatalogs();
    const emptyDocsStatus = page.locator('[role="status"]').filter({
      hasText: 'No documentation chunks matched "architecture" in ALL scope.',
    });
    await expect(emptyDocsStatus).toBeVisible();
    await expect(emptyDocsStatus).toHaveAttribute("aria-live", "polite");
    await expect(emptyDocsStatus).toHaveAttribute("aria-atomic", "true");
  });
});

test.describe("Map Room overlay slots and portaled header disclosures (WCAG 2.2 SC 2.4.11 / 2.4.3)", () => {
  test("verifies portaled MapHeader Project Workspace disclosure is unclipped across 1280px, 768px, and 200% zoom with Escape focus return", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);

    for (const vp of [
      { width: 1280, height: 800, label: "1280px" },
      { width: 768, height: 800, label: "768px" },
      { width: 640, height: 400, label: "200%-zoom" },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/");

      const header = page.locator(".vibe-header");
      await expect(header).toBeVisible();

      const projectBtn = page.getByRole("button", { name: /VibeTrace/i });
      await expect(projectBtn).toBeVisible();
      await projectBtn.focus();
      await page.keyboard.press("Enter");

      await expect(projectBtn).toHaveAttribute("aria-expanded", "true");
      const panelId = await projectBtn.getAttribute("aria-controls");
      expect(panelId).toBeTruthy();

      const panel = page.locator(`[id="${panelId!}"]`);
      await expect(panel).toBeVisible();

      // Verify panel is portaled outside .vibe-header and rendered at --z-dropdown (50)
      const portalInfo = await panel.evaluate((el) => {
        const insideHeader = Boolean(el.closest(".vibe-header"));
        const portalWrapper = el.parentElement;
        const zIndex = portalWrapper ? window.getComputedStyle(portalWrapper).zIndex : "";
        const rect = el.getBoundingClientRect();
        const headerRect = document.querySelector(".vibe-header")!.getBoundingClientRect();
        return {
          insideHeader,
          zIndex,
          rect: {
            top: rect.top,
            bottom: rect.bottom,
            left: rect.left,
            right: rect.right,
            width: rect.width,
            height: rect.height,
          },
          headerBottom: headerRect.bottom,
          viewportWidth: window.innerWidth,
          viewportHeight: window.innerHeight,
        };
      });

      expect(
        portalInfo.insideHeader,
        `${vp.label}: panel should be portaled outside .vibe-header`
      ).toBe(false);
      expect(portalInfo.zIndex, `${vp.label}: portal wrapper should use --z-dropdown (50)`).toBe(
        "50"
      );
      expect(
        portalInfo.rect.width,
        `${vp.label}: panel should render at full 280px width`
      ).toBeGreaterThanOrEqual(278);
      expect(
        portalInfo.rect.height,
        `${vp.label}: panel should not be vertically clipped`
      ).toBeGreaterThan(50);
      expect(
        portalInfo.rect.top,
        `${vp.label}: panel should render below trigger`
      ).toBeGreaterThanOrEqual(portalInfo.headerBottom - 16);
      expect(
        portalInfo.rect.left,
        `${vp.label}: panel left clamped in viewport`
      ).toBeGreaterThanOrEqual(0);
      expect(
        portalInfo.rect.right,
        `${vp.label}: panel right clamped in viewport`
      ).toBeLessThanOrEqual(portalInfo.viewportWidth);
      expect(
        portalInfo.rect.bottom,
        `${vp.label}: panel bottom clamped in viewport`
      ).toBeLessThanOrEqual(portalInfo.viewportHeight);

      // Focus inside the portaled panel and press Escape -> closes and restores focus to trigger
      await panel.focus();
      await page.keyboard.press("Escape");
      await expect(panel).toHaveCount(0);
      await expect(projectBtn).toHaveAttribute("aria-expanded", "false");
      await expect(projectBtn).toBeFocused();
    }
  });

  test("verifies exclusive right-rail slot coordination between FilterPanel and CodeInspectorDrawer", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // 1. Expand FilterPanel
    const filterToggle = page.getByRole("button", { name: /Layout & Filters/i });
    await filterToggle.click();
    const hideFilterBtn = page.getByRole("button", { name: "Hide" });
    await expect(hideFilterBtn).toBeVisible();
    await expect(hideFilterBtn).toBeFocused();

    // 2. Open CodeInspectorDrawer via VibeNode inspect button -> collapses FilterPanel
    const inspectBtn = page.getByRole("button", { name: "Inspect api.get_graph (endpoint)" });
    await inspectBtn.click();

    const dialog = page.getByRole("dialog", { name: "api.get_graph" });
    await expect(dialog).toBeVisible();
    await expect(hideFilterBtn).toHaveCount(0);
    await expect(filterToggle).toBeVisible();
    await expect(filterToggle).toHaveAttribute("aria-expanded", "false");

    // 3. Tab through CodeInspectorDrawer and confirm no focused element is obscured by another overlay
    for (let i = 0; i < 10; i++) {
      await page.keyboard.press("Tab");
      const obscured = await page.evaluate(() => {
        const active = document.activeElement as HTMLElement | null;
        if (!active || active === document.body) return null;
        const rect = active.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) return null;
        const cx = Math.min(window.innerWidth - 1, Math.max(0, rect.left + rect.width / 2));
        const cy = Math.min(window.innerHeight - 1, Math.max(0, rect.top + rect.height / 2));
        const topEl = document.elementFromPoint(cx, cy);
        const isHit = Boolean(
          topEl && (topEl === active || active.contains(topEl) || topEl.contains(active))
        );
        const headerRect = document.querySelector(".vibe-header")?.getBoundingClientRect();
        const hiddenByHeader = Boolean(
          headerRect &&
            !active.closest(".vibe-header") &&
            rect.top < headerRect.bottom &&
            rect.bottom <= headerRect.bottom
        );
        return { isHit, hiddenByHeader, tag: active.tagName, text: active.textContent?.trim() };
      });
      if (obscured) {
        expect(
          obscured.hiddenByHeader,
          `Focused ${obscured.tag} (${obscured.text}) hidden by header`
        ).toBe(false);
        expect(
          obscured.isHit,
          `Focused ${obscured.tag} (${obscured.text}) obscured by another element`
        ).toBe(true);
      }
    }

    // 4. Expanding FilterPanel while CodeInspectorDrawer is open closes inspector and keeps focus inside FilterPanel
    await filterToggle.click();
    await expect(dialog).toHaveCount(0);
    await expect(hideFilterBtn).toBeVisible();
    await expect(hideFilterBtn).toBeFocused();
  });

  test("verifies WCAG 2.2 SC 2.4.11 focus-not-obscured, scroll-padding-top, and responsive collision rules at 768px and 200% zoom", async ({
    page,
  }) => {
    await mockVibeTraceApis(page);
    await page.setViewportSize({ width: 768, height: 800 });
    await page.goto("/");

    // Open TreeSidebar at 768px
    const sidebarToggle = page.getByRole("button", { name: /Code Hierarchy Sidebar/i });
    await sidebarToggle.click();
    const sidebar = page.getByRole("complementary", { name: "Code Hierarchy" });
    await expect(sidebar).toBeVisible();

    // Verify scroll-padding-top: 88px on .tree-sidebar-body (WCAG 2.2 Technique C43)
    const sidebarScrollPadding = await page
      .locator(".tree-sidebar-body")
      .evaluate((el) => window.getComputedStyle(el).scrollPaddingTop);
    expect(sidebarScrollPadding).toBe("88px");

    // Expanding FilterPanel at 768px collapses TreeSidebar so overlays don't overlap TracePathBar
    const filterToggle = page.getByRole("button", { name: /Layout & Filters/i });
    await filterToggle.click();
    await expect(sidebar).toHaveCount(0);
    const hideFilterBtn = page.getByRole("button", { name: "Hide" });
    await expect(hideFilterBtn).toBeVisible();

    // Verify FilterPanel and TracePathBar do not overlap horizontally
    const filterAndTraceOverlap = await page.evaluate(() => {
      const tracePanel = document.querySelector(".react-flow__panel.top.left");
      const rightPanels = Array.from(document.querySelectorAll(".react-flow__panel.top.right"));
      const filterPanel = rightPanels.find((el) => el.textContent?.includes("Controls"));
      if (!tracePanel || !filterPanel) return false;
      const a = tracePanel.getBoundingClientRect();
      const b = filterPanel.getBoundingClientRect();
      return !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top);
    });
    expect(filterAndTraceOverlap).toBe(false);

    // Verify scroll-padding-top: 88px on FilterPanel scrollable container
    const filterScrollPadding = await page
      .locator(".react-flow__panel.top.right .map-scroll-container")
      .first()
      .evaluate((el) => window.getComputedStyle(el).scrollPaddingTop);
    expect(filterScrollPadding).toBe("88px");

    // Verify 200% zoom viewport (640x400): opening CodeInspectorDrawer collapses FilterPanel and TreeSidebar
    await page.setViewportSize({ width: 640, height: 400 });
    await page.getByRole("button", { name: /GPU Turbo/i }).click();
    const navigatorBtn = page.getByRole("button", { name: /graph symbol/i });
    await navigatorBtn.focus();
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("dialog", { name: "src.App" });
    await expect(dialog).toBeVisible();
    await expect(hideFilterBtn).toHaveCount(0);
    await expect(sidebar).toHaveCount(0);

    // Verify CodeInspectorDrawer does not overflow the 640px viewport horizontally and has scroll-padding-top: 88px
    const drawerMetrics = await dialog.evaluate((el) => {
      const rect = el.getBoundingClientRect();
      const cs = window.getComputedStyle(el);
      const panelWrapper = el.closest(".react-flow__panel");
      const panelZ = panelWrapper ? window.getComputedStyle(panelWrapper).zIndex : "";
      return {
        left: rect.left,
        right: rect.right,
        scrollPaddingTop: cs.scrollPaddingTop,
        panelZ,
        viewportWidth: window.innerWidth,
      };
    });
    expect(drawerMetrics.left).toBeGreaterThanOrEqual(0);
    expect(drawerMetrics.right).toBeLessThanOrEqual(drawerMetrics.viewportWidth);
    expect(drawerMetrics.scrollPaddingTop).toBe("88px");
    expect(drawerMetrics.panelZ).toBe("15");
  });
});
