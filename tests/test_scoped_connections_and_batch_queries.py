"""Regression, parity, and chunking tests for scoped connections and batched frontier queries."""

from __future__ import annotations

import concurrent.futures
import sqlite3
from collections import deque
from pathlib import Path
from typing import Any, Literal

import pytest

from vibetrace.indexer.db import Edge, IndexerDB, Node
from vibetrace.indexer.db_queries import _clean_path
from vibetrace.services.call_tree_service import CallTreeNode, CallTreeResult, build_call_tree
from vibetrace.services.graph_service import (
    GraphTraverser,
    build_call_stack,
    compute_impact_analysis,
    safe_str,
)
from vibetrace.services.trace_service import trace_execution_path


def _populate_complex_graph(db: IndexerDB) -> None:
    """Populate a graph with cycles, diamonds, multi-edges, same-file edges, and imports."""
    nodes = [
        Node(
            id="core_a",
            name="core_a",
            qualified_name="core.core_a",
            kind="function",
            file_path="src/core.py",
            start_line=1,
            end_line=10,
        ),
        Node(
            id="core_b",
            name="core_b",
            qualified_name="core.core_b",
            kind="function",
            file_path="src/core.py",
            start_line=12,
            end_line=20,
        ),
        Node(
            id="mid_1",
            name="mid_1",
            qualified_name="svc.mid_1",
            kind="function",
            file_path="src/svc.py",
            start_line=1,
            end_line=20,
        ),
        Node(
            id="mid_2",
            name="mid_2",
            qualified_name="svc.mid_2",
            kind="function",
            file_path="src/svc.py",
            start_line=25,
            end_line=40,
        ),
        Node(
            id="shared_leaf",
            name="shared_leaf",
            qualified_name="leaf.shared_leaf",
            kind="function",
            file_path="src/leaf.py",
            start_line=1,
            end_line=10,
        ),
        Node(
            id="api_entry",
            name="api_entry",
            qualified_name="api.api_entry",
            kind="function",
            file_path="src/api.py",
            start_line=1,
            end_line=30,
        ),
        Node(
            id="cli_entry",
            name="cli_entry",
            qualified_name="cli.cli_entry",
            kind="function",
            file_path="src/cli.py",
            start_line=1,
            end_line=20,
        ),
    ]

    edges = [
        # Top-down call graph from api_entry with diamond, cycle, multi-edges, and call lines
        Edge(from_node_id="api_entry", to_node_id="mid_2", relation_type="calls", call_line=15),
        Edge(from_node_id="api_entry", to_node_id="mid_1", relation_type="calls", call_line=5),
        # Duplicate (child, call_line) to test deduplication
        Edge(from_node_id="api_entry", to_node_id="mid_1", relation_type="calls", call_line=5),
        # Same child at a different call_line
        Edge(from_node_id="api_entry", to_node_id="mid_1", relation_type="routes", call_line=10),
        # Non-call import edge (ignored by call_tree and trace_execution_path)
        Edge(from_node_id="api_entry", to_node_id="core_a", relation_type="imports", call_line=1),
        # Diamond & cycle
        Edge(from_node_id="mid_1", to_node_id="core_a", relation_type="calls", call_line=8),
        Edge(from_node_id="mid_1", to_node_id="shared_leaf", relation_type="calls", call_line=12),
        Edge(from_node_id="mid_2", to_node_id="core_a", relation_type="references", call_line=30),
        Edge(from_node_id="mid_2", to_node_id="shared_leaf", relation_type="calls", call_line=32),
        Edge(from_node_id="mid_2", to_node_id="api_entry", relation_type="calls", call_line=35),
        # Same-file dependency inside src/core.py
        Edge(from_node_id="core_b", to_node_id="core_a", relation_type="calls", call_line=15),
        Edge(from_node_id="core_a", to_node_id="shared_leaf", relation_type="calls", call_line=6),
        # Self-cycle on shared_leaf
        Edge(
            from_node_id="shared_leaf", to_node_id="shared_leaf", relation_type="calls", call_line=4
        ),
        # Level-3 impact caller
        Edge(from_node_id="cli_entry", to_node_id="api_entry", relation_type="calls", call_line=10),
    ]

    db.batch_save_workspace_index([("src/bulk.py", "h1", nodes, edges, None, None)])


def _count_connects(monkeypatch: pytest.MonkeyPatch, fn: Any) -> tuple[int, Any]:
    real_connect = sqlite3.connect
    connect_calls = 0

    def wrapped_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        nonlocal connect_calls
        connect_calls += 1
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", wrapped_connect)
    result = fn()
    return connect_calls, result


def _reference_compute_impact(
    db: IndexerDB, normalized_path: str
) -> tuple[int, dict[int, list[str]]]:
    """Reference pre-change single-node implementation of compute_impact_analysis."""
    norm_p = _clean_path(normalized_path)
    file_nodes = db.get_nodes_in_file(norm_p)
    if not file_nodes:
        return 0, {}

    queue = deque((n["id"], 0, n["name"]) for n in file_nodes)
    visited = {n["id"] for n in file_nodes}
    impacts_by_level: dict[int, list[str]] = {1: [], 2: [], 3: []}
    total_impact = 0

    while queue:
        curr_id, depth, path_desc = queue.popleft()
        if depth >= 3:
            continue
        for dep in db.get_incoming_dependents(curr_id):
            if dep["id"] in visited:
                continue
            next_depth = depth + 1
            if dep["file_path"] != norm_p and next_depth <= 3:
                entry = (
                    f"- **`{dep['name']}`** (`{dep['file_path']}`) "
                    f"depends on `{path_desc}` via `{dep['relation_type']}`"
                )
                impacts_by_level[next_depth].append(entry)
                total_impact += 1
            visited.add(dep["id"])
            queue.append((dep["id"], next_depth, dep["name"]))

    return total_impact, impacts_by_level


def _reference_build_call_tree(
    db: IndexerDB,
    root_symbol: str,
    max_depth: int = 3,
    relations: tuple[str, ...] = ("calls", "routes"),
    max_nodes: int = 500,
) -> CallTreeResult:
    """Reference pre-change single-node implementation of build_call_tree."""
    matches = db.find_nodes_by_name(root_symbol)
    if not matches:
        return CallTreeResult(root_symbol=root_symbol, found=False, max_depth=max_depth)
    root_data = matches[0]
    collected_node_ids: list[str] = [root_data["id"]]
    seen_node_ids: set[str] = {root_data["id"]}
    total_nodes_count = [1]

    def _traverse(
        node_id: str,
        node_info: dict[str, Any],
        current_depth: int,
        ancestor_ids: set[str],
        relation: str | None = None,
        call_line: int | None = None,
    ) -> CallTreeNode:
        is_cycle = node_id in ancestor_ids
        tree_node = CallTreeNode(
            id=node_id,
            name=node_info["name"],
            qualified_name=node_info.get("qualified_name") or node_info["name"],
            kind=node_info.get("kind") or "function",
            file_path=node_info.get("file_path") or "",
            start_line=node_info.get("start_line"),
            end_line=node_info.get("end_line"),
            signature=node_info.get("signature"),
            relation_type=relation,
            call_line=call_line,
            depth=current_depth,
            is_cycle=is_cycle,
        )
        if is_cycle or current_depth >= max_depth or total_nodes_count[0] >= max_nodes:
            return tree_node

        next_ancestors = ancestor_ids | {node_id}
        callees = db.get_neighbors(node_id, "down")
        filtered = [c for c in callees if c.get("relation_type") in relations]
        filtered.sort(
            key=lambda x: (
                x.get("call_line") if x.get("call_line") is not None else 999999,
                x.get("name") or "",
            )
        )
        seen_child_at_line: set[tuple[str, int | None]] = set()
        for edge in filtered:
            if total_nodes_count[0] >= max_nodes:
                break
            child_id = edge["neighbor_id"]
            c_line = edge.get("call_line")
            pair_key = (child_id, c_line)
            if pair_key in seen_child_at_line:
                continue
            seen_child_at_line.add(pair_key)
            if child_id not in seen_node_ids:
                seen_node_ids.add(child_id)
                collected_node_ids.append(child_id)
            total_nodes_count[0] += 1
            tree_node.children.append(
                _traverse(
                    child_id,
                    edge,
                    current_depth + 1,
                    next_ancestors,
                    edge.get("relation_type", "calls"),
                    c_line,
                )
            )
        return tree_node

    root_tree = _traverse(root_data["id"], root_data, 0, set())
    return CallTreeResult(
        root_symbol=root_symbol,
        found=True,
        max_depth=max_depth,
        tree=root_tree,
        total_nodes=total_nodes_count[0],
        node_ids=collected_node_ids,
    )


def _reference_traverse_lines(
    db: IndexerDB,
    start_id: str,
    start_name: str,
    max_depth: int,
    direction: Literal["up", "down"],
    relation_types: tuple[str, ...] | None,
) -> list[str]:
    """Reference pre-change single-node DFS traversal for GraphTraverser."""
    visited: set[str] = set()
    output: list[str] = []

    def _walk(
        current_id: str,
        depth: int,
        indent: int,
        path_stack: list[str],
        ancestor_ids: set[str],
    ) -> None:
        if depth > max_depth:
            return
        if current_id in ancestor_ids:
            output.append(f"{'  ' * indent}{safe_str('🔄 [CYCLE DETECTED - circular dependency]')}")
            return
        if current_id in visited:
            output.append(f"{'  ' * indent}{safe_str('↪ [already traversed in another branch]')}")
            return
        visited.add(current_id)
        next_ancestors = ancestor_ids | {current_id}
        prefix = safe_str("← called by") if direction == "up" else safe_str("→ calls")
        for n in db.get_neighbors(current_id, direction, relation_types=relation_types):
            current_path = [*path_stack, n["name"]]
            breadcrumb = " > ".join(current_path)
            call_line = n.get("call_line")
            loc_suffix = f":L{call_line}" if call_line else ""
            output.append(
                f"{'  ' * indent}- {prefix} `{breadcrumb}` ({n['relation_type']}) "
                f"in `{n['file_path']}{loc_suffix}`"
            )
            _walk(n["neighbor_id"], depth + 1, indent + 1, current_path, next_ancestors)

    _walk(start_id, 1, 0, [start_name], set())
    return output


def test_connection_count_at_most_one_per_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All four traversal services must open at most 1 SQLite connection on disk-backed DBs."""
    db = IndexerDB(str(tmp_path / "conn_count.db"))
    _populate_complex_graph(db)

    imp_conns, (total_impact, _) = _count_connects(
        monkeypatch, lambda: compute_impact_analysis(db, "src/core.py")
    )
    assert imp_conns <= 1
    assert total_impact > 0

    ct_conns, ct_res = _count_connects(
        monkeypatch, lambda: build_call_tree(db, "api_entry", max_depth=4, max_nodes=500)
    )
    assert ct_conns <= 1
    assert ct_res.found is True

    cs_conns, (cs_found, cs_out, _) = _count_connects(
        monkeypatch, lambda: build_call_stack(db, "api_entry", direction="both", max_depth=4)
    )
    assert cs_conns <= 1
    assert cs_found is True
    assert len(cs_out) > 0

    tr_conns, tr_res = _count_connects(
        monkeypatch,
        lambda: trace_execution_path(db, "cli_entry", "shared_leaf", max_depth=6),
    )
    assert tr_conns <= 1
    assert tr_res.found is True
    assert len(tr_res.hops) >= 2


def test_connection_scope_reentrancy_cleanup_and_thread_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """connection_scope must be reentrant, close deterministically, and isolate threads."""
    db = IndexerDB(str(tmp_path / "scope.db"))
    _populate_complex_graph(db)

    def run_nested() -> tuple[sqlite3.Connection, bool]:
        with db.connection_scope() as outer_conn:
            with db.connection_scope() as inner_conn:
                assert inner_conn is outer_conn
                nodes = db.get_nodes_in_file("src/core.py")
                assert len(nodes) == 2
            # Outer scope still active after inner scope exits
            assert db.get_node("core_a") is not None
            return outer_conn, True

    connects, (closed_conn, ok) = _count_connects(monkeypatch, run_nested)
    assert ok is True
    assert connects == 1

    # Connection must be closed once the outermost scope exits
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        closed_conn.execute("SELECT 1")

    # Exception inside outer scope must still close connection cleanly
    leaked: list[sqlite3.Connection] = []

    def _raise_in_scope() -> None:
        with db.connection_scope() as c:
            leaked.append(c)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        _raise_in_scope()
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        leaked[0].execute("SELECT 1")

    # In-memory DB preserves _mem_conn across connection_scope exits
    mem_db = IndexerDB(":memory:")
    _populate_complex_graph(mem_db)
    with mem_db.connection_scope() as m1:
        with mem_db.connection_scope() as m2:
            assert m1 is m2
            assert mem_db.get_node("core_a") is not None
    assert mem_db.get_node("core_a") is not None
    mem_db.close()

    # Concurrent threads sharing one IndexerDB get isolated connections
    def worker(_worker_idx: int) -> int:
        with db.connection_scope():
            total, _impacts = compute_impact_analysis(db, "src/core.py")
            return total

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(worker, range(8)))
    assert all(r == results[0] and r > 0 for r in results)


def test_output_parity_across_cyclic_multi_edge_and_capped_graphs(tmp_path: Path) -> None:
    """Batched traversals must produce identical outputs to single-node reference algorithms."""
    db = IndexerDB(str(tmp_path / "parity.db"))
    _populate_complex_graph(db)

    # 1. compute_impact_analysis parity
    expected_impact = _reference_compute_impact(db, "src/core.py")
    actual_impact = compute_impact_analysis(db, "src/core.py")
    assert actual_impact == expected_impact

    # 2. build_call_tree parity (uncapped, cyclic, and max_nodes-capped)
    for max_depth, max_nodes in [(4, 500), (4, 4), (0, 500), (3, 1)]:
        expected_tree = _reference_build_call_tree(
            db, "api_entry", max_depth=max_depth, max_nodes=max_nodes
        )
        actual_tree = build_call_tree(db, "api_entry", max_depth=max_depth, max_nodes=max_nodes)
        assert actual_tree.model_dump() == expected_tree.model_dump()

    # Empty relations tuple returns root with no children
    empty_rel_tree = build_call_tree(db, "api_entry", max_depth=4, relations=())
    assert empty_rel_tree.tree is not None
    assert empty_rel_tree.tree.children == []
    assert empty_rel_tree.total_nodes == 1

    # 3. GraphTraverser.traverse parity (both up and down, cycles + already-traversed markers)
    for direction in ("down", "up"):
        start_id = "api_entry" if direction == "down" else "shared_leaf"
        expected_lines = _reference_traverse_lines(
            db,
            start_id,
            start_id,
            max_depth=4,
            direction=direction,
            relation_types=("calls", "routes"),
        )
        traverser = GraphTraverser(db, relation_types=("calls", "routes"))
        traverser.traverse(start_id, 1, 4, direction, 0, path_stack=[start_id])
        assert traverser.output == expected_lines

    # 4. trace_execution_path parity (ignores imports, respects shortest hops and relation priority)
    trace_res = trace_execution_path(db, "cli_entry", "core_a", max_depth=6)
    assert trace_res.found is True
    # Must NOT use the api_entry --imports--> core_a shortcut;
    # must go cli_entry -> api_entry -> mid_1 -> core_a
    hop_pairs = [(h.from_node.id, h.to_node.id, h.relation_type) for h in trace_res.hops]
    assert all(rel != "imports" for _, _, rel in hop_pairs)
    assert hop_pairs[0] == ("cli_entry", "api_entry", "calls")
    assert hop_pairs[-1][1] == "core_a"
    assert len(hop_pairs) == 3


def test_batch_queries_chunking_over_1200_node_ids(tmp_path: Path) -> None:
    """get_neighbors_batch and get_incoming_dependents_batch must chunk >1,200 IDs cleanly."""
    db = IndexerDB(str(tmp_path / "chunking.db"))
    num_nodes = 1250
    nodes = [
        Node(
            id=f"node_{i}",
            name=f"fn_{i:04d}",
            qualified_name=f"mod.fn_{i:04d}",
            kind="function",
            file_path=f"src/file_{i % 25:02d}.py",
            start_line=i + 1,
            end_line=i + 2,
        )
        for i in range(num_nodes)
    ]
    edges = [
        Edge(
            from_node_id=f"node_{i}",
            to_node_id=f"node_{(i + 1) % num_nodes}",
            relation_type="calls" if i % 2 == 0 else "routes",
            call_line=i + 1,
        )
        for i in range(num_nodes)
    ]
    db.batch_save_workspace_index([("src/chunk.py", "hc", nodes, edges, None, None)])

    all_ids = [f"node_{i}" for i in range(num_nodes)]

    down_batch = db.get_neighbors_batch(all_ids, "down")
    up_batch = db.get_neighbors_batch(all_ids, "up", relation_types=("calls", "routes"))
    dep_batch = db.get_incoming_dependents_batch(all_ids)

    assert len(down_batch) == num_nodes
    assert len(up_batch) == num_nodes
    assert len(dep_batch) == num_nodes

    # Spot-check parity across chunk boundaries (chunk 0, 1, 2)
    for idx in (0, 1, 499, 500, 501, 999, 1000, 1249):
        nid = f"node_{idx}"
        assert down_batch[nid] == db.get_neighbors(nid, "down")
        assert up_batch[nid] == db.get_neighbors(nid, "up", relation_types=("calls", "routes"))
        assert dep_batch[nid] == db.get_incoming_dependents(nid)


def test_get_nodes_in_files_batch_parity_and_normalization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """get_nodes_in_files_batch matches get_nodes_in_file across path variants and missing files."""
    db = IndexerDB(str(tmp_path / "nodes_batch.db"))
    nodes = [
        Node(
            id="core_b",
            name="beta",
            qualified_name="core.beta",
            kind="function",
            file_path="src/core.py",
            start_line=10,
            end_line=20,
            signature="def beta():",
            docstring="Beta doc",
        ),
        Node(
            id="core_a",
            name="alpha",
            qualified_name="core.alpha",
            kind="function",
            file_path="src/core.py",
            start_line=10,
            end_line=15,
            signature="def alpha():",
            docstring="Alpha doc",
        ),
        Node(
            id="core_early",
            name="zeta",
            qualified_name="core.zeta",
            kind="function",
            file_path="src/core.py",
            start_line=1,
            end_line=8,
        ),
        Node(
            id="svc_fn",
            name="handle",
            qualified_name="svc.handle",
            kind="function",
            file_path="src/svc.py",
            start_line=5,
            end_line=25,
        ),
    ]
    db.batch_save_workspace_index([("src/bulk.py", "h1", nodes, [], None, None)])

    # Empty input opens 0 connections and returns {}
    empty_conns, empty_res = _count_connects(monkeypatch, lambda: db.get_nodes_in_files_batch([]))
    assert empty_conns == 0
    assert empty_res == {}

    # Single file parity (including start_line ASC, name ASC tie-breaking)
    single_conns, single_res = _count_connects(
        monkeypatch, lambda: db.get_nodes_in_files_batch(["src/core.py"])
    )
    assert single_conns == 1
    assert single_res == {"src/core.py": db.get_nodes_in_file("src/core.py")}
    assert [n["name"] for n in single_res["src/core.py"]] == ["zeta", "alpha", "beta"]

    # Duplicates, unnormalized paths (./ and backslashes), and missing files
    raw_paths = [
        "./src/core.py",
        "src\\core.py",
        "src/core.py",
        "././src/svc.py",
        "src/does_not_exist.py",
        "./src/does_not_exist.py",
    ]
    batch_conns, batch_res = _count_connects(
        monkeypatch, lambda: db.get_nodes_in_files_batch(raw_paths)
    )
    assert batch_conns == 1
    assert list(batch_res.keys()) == ["src/core.py", "src/svc.py", "src/does_not_exist.py"]
    for norm_path in batch_res:
        assert batch_res[norm_path] == db.get_nodes_in_file(norm_path)
    assert batch_res["src/does_not_exist.py"] == []


def test_get_nodes_in_files_batch_chunking_over_500_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """get_nodes_in_files_batch must chunk >500 file paths cleanly in one connection."""
    db = IndexerDB(str(tmp_path / "nodes_chunking.db"))
    num_files = 1100
    nodes = [
        Node(
            id=f"n_{i}",
            name=f"fn_{i:04d}",
            qualified_name=f"mod_{i:04d}.fn_{i:04d}",
            kind="function",
            file_path=f"src/file_{i:04d}.py",
            start_line=1,
            end_line=10,
        )
        for i in range(num_files)
    ]
    db.batch_save_workspace_index([("src/chunk_files.py", "hf", nodes, [], None, None)])

    all_paths = [f"src/file_{i:04d}.py" for i in range(num_files)] + ["src/missing_tail.py"]
    conns, batch = _count_connects(monkeypatch, lambda: db.get_nodes_in_files_batch(all_paths))
    assert conns == 1
    assert len(batch) == num_files + 1
    assert batch["src/missing_tail.py"] == []

    for idx in (0, 1, 499, 500, 501, 999, 1000, 1099):
        fp = f"src/file_{idx:04d}.py"
        assert batch[fp] == db.get_nodes_in_file(fp)
