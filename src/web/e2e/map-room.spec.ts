import { expect, test } from "@playwright/test";

test.describe("VibeGraph Map Room 2.0 E2E", () => {
  test("loads full codebase architecture map, districts, and symbols", async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Verify Header brand renders canonical VibeTrace name
    const headerTitle = page.locator(".vibe-header h1");
    await expect(headerTitle).toHaveText("VibeTrace");

    // Verify React Flow canvas renders
    const flowContainer = page.locator(".react-flow");
    await expect(flowContainer).toBeVisible({ timeout: 10000 });

    // Verify stats panel loads symbol/edge counts inside Tools popover
    const toolsBtn = page.getByRole("button", { name: "Tools", exact: true });
    await toolsBtn.click();
    const statsPanel = page.locator(".vibe-header-tools-popover .vibe-stat-chip");
    await expect(statsPanel).toBeVisible({ timeout: 15000 });
    await page.keyboard.press("Escape");

    // Verify symbol nodes are visible on canvas
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 15000 });

    // Settle ELK layout
    await page.waitForTimeout(1200);

    // Save screenshots of the full architecture map
    await page.screenshot({
      path: testInfo.outputPath("e2e_map_room_full.png"),
      fullPage: true,
    });
    await page.screenshot({
      path: testInfo.outputPath("e2e_map_room.png"),
      fullPage: true,
    });
  });

  test("can filter symbols by search input", async ({ page }) => {
    await page.goto("/");
    const searchInput = page.getByPlaceholder("Search symbols...");
    await expect(searchInput).toBeVisible();

    await searchInput.fill("CodeInspectorDrawer");
    await expect(searchInput).toHaveValue("CodeInspectorDrawer");
  });

  test("can trigger execution trace in TracePathBar and isolate tracepath", async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    // Wait for initial load
    await expect(page.locator(".vibe-node").first()).toBeVisible({ timeout: 15000 });

    // Expand collapsed Tracepath pill
    await page.getByRole("button", { name: "Tracepath" }).click();

    const fromInput = page.getByPlaceholder("From symbol...");
    const toInput = page.getByPlaceholder("To symbol...");
    const traceBtn = page.getByRole("button", { name: "Trace", exact: true });

    await fromInput.fill("App");
    await toInput.fill("CodeInspectorDrawer");
    await expect(traceBtn).toBeEnabled();

    await traceBtn.click();
    await expect(page.locator(".glass-panel").filter({ hasText: "hop(s):" })).toBeVisible({
      timeout: 10000,
    });

    // Verify Header reflects trace mode
    await expect(page.locator(".vibe-header")).toContainText("Trace:");

    // Wait for ELK trace layout animation to settle
    await page.waitForTimeout(1000);

    // Save isolated trace screenshot in Playwright test output directory
    await page.screenshot({
      path: testInfo.outputPath("e2e_map_room_trace.png"),
      fullPage: true,
    });
  });
});
