import { describe, expect, test } from "bun:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Disclosure, SkipLink } from "../../../components/ui";
import {
  CODE_INSPECTOR_INSET,
  computeMapRoomLayout,
  TREE_SIDEBAR_INSET,
} from "../hooks/useMapRoomLayout";

describe("computeMapRoomLayout (WCAG 2.2 SC 2.4.11)", () => {
  test("returns zero insets when sidebar and inspector are closed", () => {
    const layout = computeMapRoomLayout({
      viewportWidth: 1280,
      isSidebarOpen: false,
      isInspectorOpen: false,
    });
    expect(layout.leftInset).toBe(0);
    expect(layout.rightInset).toBe(0);
    expect(layout.canDockRightRail).toBe(true);
    expect(layout.isCompactViewport).toBe(false);
  });

  test("reserves left inset for TreeSidebar on desktop viewports", () => {
    const layout = computeMapRoomLayout({
      viewportWidth: 1280,
      isSidebarOpen: true,
      isInspectorOpen: false,
    });
    expect(layout.leftInset).toBe(TREE_SIDEBAR_INSET);
    expect(layout.rightInset).toBe(0);
    expect(layout.canDockRightRail).toBe(true);
  });

  test("docks FilterPanel beside CodeInspectorDrawer on wide viewports", () => {
    const layout = computeMapRoomLayout({
      viewportWidth: 1280,
      isSidebarOpen: true,
      isInspectorOpen: true,
    });
    expect(layout.leftInset).toBe(TREE_SIDEBAR_INSET);
    expect(layout.canDockRightRail).toBe(true);
    expect(layout.rightInset).toBe(CODE_INSPECTOR_INSET);
  });

  test("switches right rail to stacked mode on narrower viewports so FilterPanel collapses", () => {
    const layout = computeMapRoomLayout({
      viewportWidth: 820,
      isSidebarOpen: false,
      isInspectorOpen: true,
    });
    expect(layout.canDockRightRail).toBe(false);
    expect(layout.rightInset).toBe(0);
    expect(layout.isCompactViewport).toBe(false);
  });

  test("marks mobile viewports compact and zeroes horizontal insets", () => {
    const layout = computeMapRoomLayout({
      viewportWidth: 320,
      isSidebarOpen: true,
      isInspectorOpen: true,
    });
    expect(layout.isCompactViewport).toBe(true);
    expect(layout.leftInset).toBe(0);
    expect(layout.rightInset).toBe(0);
    expect(layout.canDockRightRail).toBe(false);
  });
});

describe("SkipLink & Disclosure primitives", () => {
  test("SkipLink renders sr-only-focusable anchor targeting #main-content", () => {
    const html = renderToStaticMarkup(React.createElement(SkipLink));
    expect(html).toContain('href="#main-content"');
    expect(html).toContain("sr-only-focusable");
    expect(html).toContain("vibe-skip-link");
    expect(html).toContain("Skip to main content");
  });

  test("Disclosure renders trigger with aria-controls and supports renderPanel helper", () => {
    const html = renderToStaticMarkup(
      <Disclosure defaultOpen portal>
        {({ triggerProps, panelProps, renderPanel }) => (
          <div>
            <button {...triggerProps} type="button">
              Workspace
            </button>
            {renderPanel(<div {...panelProps}>Dropdown Body</div>)}
          </div>
        )}
      </Disclosure>
    );
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("aria-controls=");
    expect(html).toContain("Dropdown Body");
  });
});
