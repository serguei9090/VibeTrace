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
];

async function mockMapRoomApis(page: Page) {
  await page.route("**/api/graph**", async (route) => {
    await route.fulfill({
      json: {
        nodes: mockNodes,
        edges: mockEdges,
        root_node_ids: mockNodes.map((n) => n.id),
      },
    });
  });

  await page.route("**/api/search**", async (route) => {
    await route.fulfill({ json: mockNodes });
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

  await page.route("**/api/node/*/neighbors**", async (route) => {
    await route.fulfill({
      json: {
        center_node: mockNodes[0],
        nodes: mockNodes,
        edges: mockEdges,
        caller_count: 0,
        callee_count: 1,
      },
    });
  });

  await page.route("**/api/vibe/guard**", async (route) => {
    await route.fulfill({
      json: { found: true, symbol: "App", total_callers: 0, callers: [], safety_advisory: "Safe" },
    });
  });

  await page.route("**/api/splits/audit**", async (route) => {
    await route.fulfill({
      json: {
        total_splits: 0,
        approved_count: 0,
        modified_count: 0,
        new_unapproved_count: 0,
        splits: [],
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
    await route.fulfill({
      json: {
        total_functions_audited: 0,
        high_complexity_functions: 0,
        total_findings: 0,
        unapproved_count: 0,
        modified_count: 0,
        approved_count: 0,
        complexities: [],
        findings: [],
      },
    });
  });

  await page.route("**/api/saved-traces**", async (route) => {
    await route.fulfill({ json: [] });
  });

  await page.route("**/api/reachable**", async (route) => {
    await route.fulfill({ json: { reachable_symbols: [] } });
  });
}

async function getViewportTransform(page: Page): Promise<{ x: number; y: number; zoom: number }> {
  return page.locator(".react-flow__viewport").evaluate((el) => {
    const transform = el.style.transform || getComputedStyle(el).transform;
    const translateMatch = /translate\(([-\d.]+)px,\s*([-\d.]+)px\)\s*scale\(([-\d.]+)\)/.exec(
      transform
    );
    if (translateMatch) {
      return {
        x: Number.parseFloat(translateMatch[1]),
        y: Number.parseFloat(translateMatch[2]),
        zoom: Number.parseFloat(translateMatch[3]),
      };
    }
    const matrix = new DOMMatrixReadOnly(transform);
    return { x: matrix.m41, y: matrix.m42, zoom: matrix.a };
  });
}

async function loadMapRoom(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockMapRoomApis(page);
  await page.goto("/");
  await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 15000 });
  // Wait for CanvasAutoFitter (120ms delay + 400ms animation) to settle
  await page.waitForTimeout(700);
}

test.describe("Accessible Canvas Panning, MiniMap Click, and Non-Drag Node Connection", () => {
  test("single-pointer pan toolbar buttons pan in all four directions, fit view, and meet 36x36px target size", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loadMapRoom(page);

    const toolbar = page.getByRole("toolbar", { name: "Canvas panning controls" });
    await expect(toolbar).toBeVisible();

    const buttonNames = ["Pan up", "Pan down", "Pan left", "Pan right", "Fit view"];
    for (const name of buttonNames) {
      const btn = toolbar.getByRole("button", { name });
      await expect(btn).toBeVisible();
      const box = await btn.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.width).toBeGreaterThanOrEqual(36);
      expect(box!.height).toBeGreaterThanOrEqual(36);
    }

    if (process.env.CAPTURE_SCREENSHOTS === "1") {
      await page.screenshot({ path: "/tmp/canvas-pan-toolbar.png" });
    }

    const initial = await getViewportTransform(page);

    // Pan right -> x decreases
    await toolbar.getByRole("button", { name: "Pan right" }).click();
    const afterRight = await getViewportTransform(page);
    expect(afterRight.x).toBeLessThan(initial.x - 100);
    expect(Math.abs(afterRight.y - initial.y)).toBeLessThan(1);

    // Pan left -> x increases back
    await toolbar.getByRole("button", { name: "Pan left" }).click();
    const afterLeft = await getViewportTransform(page);
    expect(afterLeft.x).toBeGreaterThan(afterRight.x + 100);

    // Pan down -> y decreases
    await toolbar.getByRole("button", { name: "Pan down" }).click();
    const afterDown = await getViewportTransform(page);
    expect(afterDown.y).toBeLessThan(afterLeft.y - 100);

    // Pan up -> y increases back
    await toolbar.getByRole("button", { name: "Pan up" }).click();
    const afterUp = await getViewportTransform(page);
    expect(afterUp.y).toBeGreaterThan(afterDown.y + 100);

    // Polite debounced announcement
    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    await expect(politeAnnouncer).toContainText("Panned canvas up", { timeout: 2000 });

    // Pan away then Fit View
    await toolbar.getByRole("button", { name: "Pan right" }).click();
    await toolbar.getByRole("button", { name: "Pan right" }).click();
    const pannedFar = await getViewportTransform(page);
    expect(pannedFar.x).toBeLessThan(initial.x - 200);

    await toolbar.getByRole("button", { name: "Fit view" }).click();
    await expect
      .poll(async () => Math.abs((await getViewportTransform(page)).x - initial.x))
      .toBeLessThan(20);
    await expect(politeAnnouncer).toContainText("Fitted graph to view", { timeout: 2000 });
  });

  test("single-pointer click on MiniMap background and MiniMap node centers viewport without dragging", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loadMapRoom(page);

    const miniMapSvg = page.locator(".react-flow__minimap-svg");
    await expect(miniMapSvg).toBeVisible();

    const beforeClick = await getViewportTransform(page);
    const svgBox = await miniMapSvg.boundingBox();
    expect(svgBox).not.toBeNull();

    // Click near top-left corner of MiniMap (away from center) without dragging
    await page.mouse.click(svgBox!.x + 18, svgBox!.y + 18);
    const afterBackgroundClick = await getViewportTransform(page);
    const movedBackground =
      Math.hypot(afterBackgroundClick.x - beforeClick.x, afterBackgroundClick.y - beforeClick.y) >
      10;
    expect(movedBackground).toBe(true);

    // Click a node rect inside the MiniMap
    const miniMapNode = page.locator(".react-flow__minimap-node").first();
    await expect(miniMapNode).toBeVisible();
    await miniMapNode.click();
    const afterNodeClick = await getViewportTransform(page);
    const movedNode =
      Math.hypot(
        afterNodeClick.x - afterBackgroundClick.x,
        afterNodeClick.y - afterBackgroundClick.y
      ) > 5;
    expect(movedNode).toBe(true);

    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    await expect(politeAnnouncer).toContainText("Centered canvas on", { timeout: 2000 });
  });

  test("focus-scoped keyboard panning works on canvas and toolbar with Shift 3x step and Home fitView, and never hijacks search inputs", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loadMapRoom(page);

    const canvasRegion = page.getByRole("region", { name: "Architecture graph canvas" });
    await canvasRegion.focus();
    await expect(canvasRegion).toBeFocused();

    const start = await getViewportTransform(page);

    // Standard ArrowRight step
    await page.keyboard.press("ArrowRight");
    const afterArrowRight = await getViewportTransform(page);
    const baseDelta = start.x - afterArrowRight.x;
    expect(baseDelta).toBeGreaterThanOrEqual(115);
    expect(baseDelta).toBeLessThanOrEqual(125);

    // Shift+ArrowRight = 3x step
    await page.keyboard.press("Shift+ArrowRight");
    const afterShiftRight = await getViewportTransform(page);
    const shiftDelta = afterArrowRight.x - afterShiftRight.x;
    expect(shiftDelta).toBeGreaterThanOrEqual(350);
    expect(shiftDelta).toBeLessThanOrEqual(370);

    // ArrowUp / ArrowDown / ArrowLeft
    await page.keyboard.press("ArrowDown");
    const afterDown = await getViewportTransform(page);
    expect(afterDown.y).toBeLessThan(afterShiftRight.y - 100);

    await page.keyboard.press("ArrowUp");
    const afterUp = await getViewportTransform(page);
    expect(afterUp.y).toBeGreaterThan(afterDown.y + 100);

    await page.keyboard.press("ArrowLeft");
    const afterLeft = await getViewportTransform(page);
    expect(afterLeft.x).toBeGreaterThan(afterUp.x + 100);

    // Home resets view
    await page.keyboard.press("Home");
    await expect
      .poll(async () => Math.abs((await getViewportTransform(page)).x - start.x))
      .toBeLessThan(20);
    const afterHome = await getViewportTransform(page);

    // Focus pan toolbar button and pan with ArrowDown
    const panUpBtn = page
      .getByRole("toolbar", { name: "Canvas panning controls" })
      .getByRole("button", { name: "Pan up" });
    await panUpBtn.focus();
    await expect(panUpBtn).toBeFocused();
    await page.keyboard.press("ArrowDown");
    const afterToolbarArrow = await getViewportTransform(page);
    expect(afterToolbarArrow.y).toBeLessThan(afterHome.y - 100);

    // Guardrail 1: MapHeader search input arrow keys must NOT pan canvas
    const headerSearch = page.getByPlaceholder("Search symbols...");
    await headerSearch.fill("App");
    await headerSearch.focus();
    const beforeHeaderArrows = await getViewportTransform(page);
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Home");
    const afterHeaderArrows = await getViewportTransform(page);
    expect(afterHeaderArrows.x).toBeCloseTo(beforeHeaderArrows.x, 1);
    expect(afterHeaderArrows.y).toBeCloseTo(beforeHeaderArrows.y, 1);

    // Guardrail 2: TracePathBar inputs must NOT pan canvas
    await page.getByRole("button", { name: "Tracepath" }).click();
    const fromInput = page.getByPlaceholder("From symbol...");
    await fromInput.fill("App");
    await fromInput.focus();
    const beforeTraceArrows = await getViewportTransform(page);
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("ArrowDown");
    const afterTraceArrows = await getViewportTransform(page);
    expect(afterTraceArrows.x).toBeCloseTo(beforeTraceArrows.x, 1);
    expect(afterTraceArrows.y).toBeCloseTo(beforeTraceArrows.y, 1);

    // Guardrail 3: TreeSidebar search input must NOT pan canvas
    await page.getByRole("button", { name: /Explorer|Sidebar/i }).click();
    const sidebarSearch = page.getByPlaceholder(/Filter|Search/i).last();
    if (await sidebarSearch.isVisible()) {
      await sidebarSearch.fill("App");
      await sidebarSearch.focus();
      const beforeSidebarArrows = await getViewportTransform(page);
      await page.keyboard.press("ArrowLeft");
      await page.keyboard.press("ArrowUp");
      const afterSidebarArrows = await getViewportTransform(page);
      expect(afterSidebarArrows.x).toBeCloseTo(beforeSidebarArrows.x, 1);
      expect(afterSidebarArrows.y).toBeCloseTo(beforeSidebarArrows.y, 1);
    }
  });

  test("keyboard and single-pointer users can connect two nodes from CodeInspectorDrawer without dragging", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loadMapRoom(page);

    const initialEdgeCount = await page.locator(".react-flow__edge").count();

    // Open CodeInspectorDrawer for src.App
    const inspectBtn = page.getByRole("button", { name: /Inspect src\.App/i });
    await expect(inspectBtn).toBeVisible();
    await inspectBtn.click();

    const connectTrigger = page.getByRole("button", { name: "Connect to node" });
    await expect(connectTrigger).toBeVisible();
    const triggerBox = await connectTrigger.boundingBox();
    expect(triggerBox).not.toBeNull();
    expect(triggerBox!.height).toBeGreaterThanOrEqual(24);

    // Open Connect to node disclosure
    await connectTrigger.click();

    // Filter target nodes via searchable input
    const targetFilter = page.getByPlaceholder("Search visible nodes...");
    await expect(targetFilter).toBeVisible();
    await targetFilter.fill("get_graph");

    const targetOption = page
      .locator(".connect-node-panel")
      .getByRole("button", { name: /api\.get_graph/i });
    await expect(targetOption).toBeVisible();
    await targetOption.click();
    await expect(targetOption).toHaveAttribute("aria-pressed", "true");

    if (process.env.CAPTURE_SCREENSHOTS === "1") {
      await page.screenshot({ path: "/tmp/connect-node-disclosure.png" });
    }

    // Activate Connect button
    const connectSubmit = page.getByRole("button", { name: "Connect", exact: true });
    await expect(connectSubmit).toBeEnabled();
    await connectSubmit.click();

    // Verify a new edge was added on the canvas
    await expect(page.locator(".react-flow__edge")).toHaveCount(initialEdgeCount + 1, {
      timeout: 5000,
    });

    // Verify polite live announcement
    const politeAnnouncer = page.locator('[data-announcer="polite"]');
    await expect(politeAnnouncer).toContainText("Connected src.App to api.get_graph", {
      timeout: 2000,
    });

    // Verify disclosure closed and focus returned to trigger
    await expect(connectTrigger).toHaveAttribute("aria-expanded", "false");
    await expect(connectTrigger).toBeFocused();

    if (process.env.CAPTURE_SCREENSHOTS === "1") {
      await page.screenshot({ path: "/tmp/connect-node-edge-created.png" });
    }

    // Run axe-core scan to verify zero accessibility violations
    const axeResults = await new AxeBuilder({ page })
      .include(".canvas-nav-toolbar")
      .include(".code-inspector-drawer")
      .analyze();
    expect(axeResults.violations).toEqual([]);
  });

  test("existing pointer drag panning remains functional", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loadMapRoom(page);

    const pane = page.locator(".react-flow__pane");
    const box = await pane.boundingBox();
    expect(box).not.toBeNull();

    const beforeDrag = await getViewportTransform(page);
    const startX = box!.x + box!.width / 2;
    const startY = box!.y + box!.height / 2;

    await page.mouse.move(startX, startY);
    await page.mouse.down();
    await page.mouse.move(startX + 120, startY + 80, { steps: 6 });
    await page.mouse.up();

    const afterDrag = await getViewportTransform(page);
    expect(afterDrag.x).toBeGreaterThan(beforeDrag.x + 80);
    expect(afterDrag.y).toBeGreaterThan(beforeDrag.y + 40);
  });
});
