import { describe, expect, mock, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { TreeSidebar } from "../components/TreeSidebar";
import type { RawGraphEdge, RawGraphNode } from "../types";
import { computeSliceSignature, mergeGraphEdges, mergeGraphNodes } from "../utils/graphSlice";
import { buildPackageGraphFromSummary } from "../utils/packageGraph";
import { buildFileTree, calculateUnrevealedNeighbors } from "../utils/treeHierarchy";

const sampleNodes: RawGraphNode[] = [
  {
    id: "m1",
    name: "main",
    qualified_name: "app.main",
    kind: "function",
    file_path: "src/app/main.py",
    start_line: 1,
    end_line: 20,
    total_callers: 0,
    total_callees: 5,
    unrevealed_callers: 0,
    unrevealed_callees: 4,
  },
  {
    id: "c1",
    name: "init_config",
    qualified_name: "core.init_config",
    kind: "function",
    file_path: "src/core/config.py",
    start_line: 1,
    end_line: 12,
    total_callers: 2,
    total_callees: 3,
    unrevealed_callers: 1,
    unrevealed_callees: 3,
  },
];

const sampleEdges: RawGraphEdge[] = [
  { from_node_id: "m1", to_node_id: "c1", relation_type: "calls", call_line: 5 },
];

describe("bounded root-slice helpers", () => {
  test("calculateUnrevealedNeighbors uses backend total_callees/total_callers counts", () => {
    const visible = new Set(["m1", "c1"]);
    const neighborMap = calculateUnrevealedNeighbors(sampleNodes, sampleEdges, visible, false);

    // m1 has 5 total callees, 1 visible (c1) -> 4 unrevealed
    expect(neighborMap.get("m1")?.unrevealedCallees).toBe(4);
    expect(neighborMap.get("m1")?.unrevealedCallers).toBe(0);

    // c1 has 2 total callers, 1 visible (m1) -> 1 unrevealed; 3 total callees, 0 visible -> 3
    expect(neighborMap.get("c1")?.unrevealedCallers).toBe(1);
    expect(neighborMap.get("c1")?.unrevealedCallees).toBe(3);
  });

  test("mergeGraphNodes and mergeGraphEdges merge on-demand neighbors while preserving docstrings", () => {
    const existing: RawGraphNode[] = [
      { ...sampleNodes[0], docstring: "Cached docstring for main" },
    ];
    const incoming: RawGraphNode[] = [{ ...sampleNodes[0], unrevealed_callees: 3 }, sampleNodes[1]];

    const mergedNodes = mergeGraphNodes(existing, incoming);
    expect(mergedNodes).toHaveLength(2);
    const m1 = mergedNodes.find((n) => n.id === "m1");
    expect(m1?.docstring).toBe("Cached docstring for main");
    expect(m1?.unrevealed_callees).toBe(3);

    const mergedEdges = mergeGraphEdges(sampleEdges, [
      ...sampleEdges,
      { from_node_id: "c1", to_node_id: "leaf1", relation_type: "calls", call_line: 8 },
    ]);
    expect(mergedEdges).toHaveLength(2);
  });

  test("computeSliceSignature is stable when visible slice is unchanged and changes on edit", () => {
    const sig1 = computeSliceSignature(sampleNodes, sampleEdges);
    const sig2 = computeSliceSignature([...sampleNodes].reverse(), [...sampleEdges]);
    expect(sig1).toBe(sig2);

    const editedNodes = [{ ...sampleNodes[0], end_line: 25 }, sampleNodes[1]];
    const sig3 = computeSliceSignature(editedNodes, sampleEdges);
    expect(sig3).not.toBe(sig1);
  });

  test("buildPackageGraphFromSummary creates package nodes and edges from backend summary", () => {
    const { packageNodes, packageEdges } = buildPackageGraphFromSummary(
      [
        {
          dir: "src/app",
          short_name: "app",
          file_count: 2,
          symbol_count: 10,
          endpoint_count: 1,
          class_count: 2,
          function_count: 7,
          top_symbols: ["main"],
        },
        {
          dir: "src/core",
          short_name: "core",
          file_count: 3,
          symbol_count: 20,
          endpoint_count: 0,
          class_count: 4,
          function_count: 16,
          top_symbols: ["init_config"],
        },
      ],
      [{ from_dir: "src/app", to_dir: "src/core", calls: 5, imports: 2, routes: 0, other: 0 }],
      () => {}
    );

    expect(packageNodes).toHaveLength(2);
    expect(packageNodes[0].id).toBe("pkg:src/app");
    expect(packageEdges).toHaveLength(1);
    expect(packageEdges[0].label).toBe("5 calls");
  });

  test("TreeSidebar skips buildFileTree when closed and builds tree when opened", () => {
    const spyBuildTree = mock(buildFileTree);

    renderToStaticMarkup(
      React.createElement(TreeSidebar, {
        isOpen: false,
        onClose: () => {},
        rawNodes: sampleNodes,
        rawEdges: sampleEdges,
        revealedNodeIds: new Set(["m1"]),
        onToggleNodeVisibility: () => {},
        onFocusNode: () => {},
        onExpandNodeConnections: () => {},
        onResetToRoots: () => {},
        showAnonymous: false,
        onToggleAnonymous: () => {},
        buildTreeFn: spyBuildTree,
      })
    );
    expect(spyBuildTree).toHaveBeenCalledTimes(0);

    renderToStaticMarkup(
      React.createElement(TreeSidebar, {
        isOpen: true,
        onClose: () => {},
        rawNodes: sampleNodes,
        rawEdges: sampleEdges,
        revealedNodeIds: new Set(["m1"]),
        onToggleNodeVisibility: () => {},
        onFocusNode: () => {},
        onExpandNodeConnections: () => {},
        onResetToRoots: () => {},
        showAnonymous: false,
        onToggleAnonymous: () => {},
        buildTreeFn: spyBuildTree,
      })
    );
    expect(spyBuildTree).toHaveBeenCalledTimes(1);
  });

  test("regression: default Explorer fetchGraph requests mode=roots and slice refreshes request mode=slice", () => {
    const hookSource = readFileSync(
      join(import.meta.dir, "..", "hooks", "useMapRoomState.ts"),
      "utf-8"
    );

    // Must never make an unbounded axios.get(`${API_URL}/api/graph`) call without params
    expect(hookSource).not.toMatch(/axios\.get(?:<[^>]+>)?\(\s*`\$\{API_URL\}\/api\/graph`\s*\)/);
    // Must use mode: "roots" for initial Explorer load and mode: "slice" for revealed refreshes
    expect(hookSource).toContain('mode: "roots"');
    expect(hookSource).toContain('mode: "slice"');
    expect(hookSource).toContain('mode: "packages"');
  });
});
