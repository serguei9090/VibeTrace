import { describe, expect, test } from "bun:test";
import { ReactFlowProvider } from "@xyflow/react";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { VibeNode } from "../../../features/map-room/components/nodes/VibeNode";
import { TracePathBar } from "../../../features/map-room/components/TracePathBar";
import { AccessibleTabPanel, Disclosure, ScrollRegion } from "../index";

describe("ScrollRegion primitive (WCAG 2.2 SC 2.1.1, 2.4.7, 4.1.2)", () => {
  test("renders role=region, tabIndex=0, .vibe-scroll-region, and aria-label", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        ScrollRegion,
        { "aria-label": "Source code preview", id: "code-panel" },
        React.createElement("pre", null, "const x = 1;")
      )
    );
    expect(html).toContain('role="region"');
    expect(html).toContain('tabindex="0"');
    expect(html).toContain('class="vibe-scroll-region"');
    expect(html).toContain('aria-label="Source code preview"');
    expect(html).toContain('id="code-panel"');
  });

  test("supports aria-labelledby and merges custom className", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        ScrollRegion,
        { "aria-labelledby": "section-heading", className: "custom-scroll" },
        "Scrollable content"
      )
    );
    expect(html).toContain('role="region"');
    expect(html).toContain('tabindex="0"');
    expect(html).toContain('class="vibe-scroll-region custom-scroll"');
    expect(html).toContain('aria-labelledby="section-heading"');
  });
});

describe("AccessibleTabPanel scrollable prop (WCAG 2.2 SC 2.1.1)", () => {
  test("omits tabIndex by default when scrollable is not enabled", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        AccessibleTabPanel,
        { id: "panel-1", labelledBy: "tab-1" },
        "Default tab panel"
      )
    );
    expect(html).toContain('role="tabpanel"');
    expect(html).toContain('aria-labelledby="tab-1"');
    expect(html).not.toContain('tabindex="0"');
    expect(html).not.toContain("vibe-scroll-region");
  });

  test("applies tabIndex=0 and .vibe-scroll-region directly on role=tabpanel when scrollable is true", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        AccessibleTabPanel,
        { id: "panel-2", labelledBy: "tab-2", scrollable: true },
        "Checklist items"
      )
    );
    expect(html).toContain('role="tabpanel"');
    expect(html).toContain('tabindex="0"');
    expect(html).toContain('class="vibe-scroll-region"');
    expect(html).not.toContain('role="region"');
  });
});

describe("Disclosure metadata triggers in TracePathBar and VibeNode (WCAG 2.2 SC 2.1.1, 1.4.13, 4.1.2)", () => {
  test("TracePathBar renders native Disclosure buttons for split points without hover-only title", () => {
    const html = renderToStaticMarkup(
      React.createElement(
        ReactFlowProvider,
        null,
        React.createElement(TracePathBar, {
          apiUrl: "http://localhost:8000",
          nodes: [],
          activeTrace: {
            found: true,
            from_symbol: "api.route",
            to_symbol: "db.save",
            node_ids: ["n1", "n2"],
            hops: [],
            split_points: [
              {
                node_id: "n1",
                symbol_name: "dispatch_handler",
                total_outgoing_branches: 3,
                branch_names: ["handle_v1", "handle_v2", "handle_fallback"],
              },
            ],
          },
          onTraceResult: () => {},
        })
      )
    );

    expect(html).toContain('class="vibe-split-pill-btn"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("dispatch_handler (3 calls)");
    expect(html).not.toContain("Alternate branches out of dispatch_handler:");
  });

  test("VibeNode renders nodrag nopan Disclosure buttons for split badge, truncated decorators, and truncated signatures", () => {
    const longDecorator = "requires_admin_permission";
    const shortDecorator = "cache";
    const longSignature =
      "def process_architecture_graph(nodes: list[Node], edges: list[Edge]) -> Graph:";

    const html = renderToStaticMarkup(
      React.createElement(
        ReactFlowProvider,
        null,
        React.createElement(VibeNode, {
          id: "node-1",
          data: {
            id: "node-1",
            label: "process_architecture_graph",
            qualified_name: "core.process_architecture_graph",
            kind: "function",
            file_path: "src/core.py",
            splitBadge: "3",
            splitBranches: ["branch_a", "branch_b", "branch_c"],
            decorators: `${longDecorator},${shortDecorator}`,
            signature: longSignature,
          },
        })
      )
    );

    // Split badge is a native button with nodrag nopan and no hover-only title
    expect(html).toContain('class="nodrag nopan vibe-node-split-btn"');
    expect(html).toContain('aria-label="3 branching paths for core.process_architecture_graph"');
    expect(html).not.toContain("Branching Point (3 paths):");

    // Truncated decorator (>10 chars) is an interactive Disclosure button; short decorator (<=10 chars) stays a plain span
    expect(html).toContain('class="nodrag nopan decorator-badge decorator-badge-btn"');
    expect(html).toContain("@requires_a..");
    expect(html).toContain('<span class="decorator-badge">@cache</span>');
    expect(html).not.toContain(`title="${longDecorator}"`);
    expect(html).not.toContain(`title="${shortDecorator}"`);

    // Truncated signature (>36 chars) is an interactive Disclosure button without hover-only title
    expect(html).toContain('class="nodrag nopan vibe-node-sig-btn"');
    expect(html).not.toContain(`title="${longSignature}"`);
  });

  test("VibeNode keeps short signatures non-interactive without unnecessary tab stops or title", () => {
    const shortSig = "def ping() -> bool:";
    const html = renderToStaticMarkup(
      React.createElement(
        ReactFlowProvider,
        null,
        React.createElement(VibeNode, {
          id: "node-2",
          data: {
            id: "node-2",
            label: "ping",
            kind: "function",
            file_path: "src/ping.py",
            signature: shortSig,
          },
        })
      )
    );

    expect(html).toContain("def ping() -&gt; bool:");
    expect(html).not.toContain("vibe-node-sig-btn");
    expect(html).not.toContain('title="def ping()');
  });

  test("Disclosure renders open panel with matching id and aria-controls when defaultOpen is true", () => {
    const html = renderToStaticMarkup(
      <Disclosure defaultOpen>
        {({ triggerProps, panelProps, renderPanel }) => (
          <div>
            <button {...triggerProps} type="button">
              Show metadata
            </button>
            {renderPanel(<div {...panelProps}>Full branch metadata</div>)}
          </div>
        )}
      </Disclosure>
    );
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("aria-controls=");
    expect(html).toContain("Full branch metadata");
  });
});
