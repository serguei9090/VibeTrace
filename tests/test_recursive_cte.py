"""Tests for shortest execution path finding via find_path_recursive_cte."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from unittest.mock import patch

from vibetrace.indexer.db import Edge, IndexerDB, Node


def _make_node(node_id: str, name: str) -> Node:
    return Node(
        id=node_id,
        file_path="src/main.py",
        name=name,
        qualified_name=f"main.{name}",
        parent_id=None,
        kind="function",
        start_line=1,
        end_line=5,
        signature=f"def {name}():",
        docstring="",
        decorators=[],
        visibility="public",
    )


def test_recursive_cte_linear_path(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = IndexerDB(str(db_path))

    nodes = [_make_node(f"n_{i}", f"func_{i}") for i in range(4)]
    for n in nodes:
        db.upsert_node(n)

    # n_0 -> n_1 -> n_2 -> n_3
    edges = [
        Edge(from_node_id="n_0", to_node_id="n_1", relation_type="calls", call_line=2),
        Edge(from_node_id="n_1", to_node_id="n_2", relation_type="calls", call_line=3),
        Edge(from_node_id="n_2", to_node_id="n_3", relation_type="calls", call_line=4),
    ]
    for e in edges:
        db.upsert_edge(e)

    path = db.find_path_recursive_cte("n_0", "n_3")
    assert path is not None
    assert [n["id"] for n in path] == ["n_0", "n_1", "n_2", "n_3"]


def test_recursive_cte_cycle_and_branch(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = IndexerDB(str(db_path))

    nodes = [_make_node(f"n_{i}", f"func_{i}") for i in range(5)]
    for n in nodes:
        db.upsert_node(n)

    # n_0 -> n_1 -> n_2 -> n_0 (cycle)
    # n_1 -> n_4 (branch to target)
    edges = [
        Edge(from_node_id="n_0", to_node_id="n_1", relation_type="calls", call_line=2),
        Edge(from_node_id="n_1", to_node_id="n_2", relation_type="calls", call_line=3),
        Edge(from_node_id="n_2", to_node_id="n_0", relation_type="calls", call_line=4),
        Edge(from_node_id="n_1", to_node_id="n_4", relation_type="calls", call_line=5),
    ]
    for e in edges:
        db.upsert_edge(e)

    path = db.find_path_recursive_cte("n_0", "n_4")
    assert path is not None
    assert [n["id"] for n in path] == ["n_0", "n_1", "n_4"]


def test_recursive_cte_depth_limit(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = IndexerDB(str(db_path))

    nodes = [_make_node(f"n_{i}", f"func_{i}") for i in range(4)]
    for n in nodes:
        db.upsert_node(n)

    edges = [
        Edge(from_node_id="n_0", to_node_id="n_1", relation_type="calls", call_line=2),
        Edge(from_node_id="n_1", to_node_id="n_2", relation_type="calls", call_line=3),
        Edge(from_node_id="n_2", to_node_id="n_3", relation_type="calls", call_line=4),
    ]
    for e in edges:
        db.upsert_edge(e)

    # Distance is 3 edges, max_depth is 2 -> should return None
    path = db.find_path_recursive_cte("n_0", "n_3", max_depth=2)
    assert path is None

    # max_depth 3 -> finds path
    path = db.find_path_recursive_cte("n_0", "n_3", max_depth=3)
    assert path is not None
    assert len(path) == 4


def test_recursive_cte_unreachable_and_same_node(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = IndexerDB(str(db_path))

    nodes = [_make_node("n_0", "func_0"), _make_node("n_1", "func_1")]
    for n in nodes:
        db.upsert_node(n)

    # Disconnected nodes
    assert db.find_path_recursive_cte("n_0", "n_1") is None

    # Same node
    same_path = db.find_path_recursive_cte("n_0", "n_0")
    assert same_path is not None
    assert len(same_path) == 1
    assert same_path[0]["id"] == "n_0"


def test_recursive_cte_orphan_protection(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = IndexerDB(str(db_path))

    # n_0 and n_2 exist in nodes table, but orphan_node does NOT exist in nodes table
    n_0 = _make_node("n_0", "start_func")
    n_2 = _make_node("n_2", "target_func")
    db.upsert_node(n_0)
    db.upsert_node(n_2)

    # Edge points to an orphan node that does not exist in nodes table
    db.upsert_edge(
        Edge(from_node_id="n_0", to_node_id="orphan_node", relation_type="calls", call_line=2)
    )
    db.upsert_edge(
        Edge(from_node_id="orphan_node", to_node_id="n_2", relation_type="calls", call_line=3)
    )

    # The only edge path goes through orphan_node, which must not be traversed
    path = db.find_path_recursive_cte("n_0", "n_2")
    assert path is None

    # Start or target is an orphan node not in nodes table
    assert db.find_path_recursive_cte("orphan_node", "n_2") is None


def test_recursive_cte_allowed_relations(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = IndexerDB(str(db_path))

    nodes = [_make_node("n_0", "func_0"), _make_node("n_1", "func_1")]
    for n in nodes:
        db.upsert_node(n)

    # Edge is 'imports'
    db.upsert_edge(Edge(from_node_id="n_0", to_node_id="n_1", relation_type="imports", call_line=1))

    # When restricting to calls, it should not find the path
    path = db.find_path_recursive_cte("n_0", "n_1", allowed_relations=["calls"])
    assert path is None

    # When allowing imports, it finds the path
    path = db.find_path_recursive_cte("n_0", "n_1", allowed_relations=["imports", "calls"])
    assert path is not None
    assert len(path) == 2

    assert db.find_path_recursive_cte("n_0", "non_existent_target") is None


def test_recursive_cte_node_ids_with_commas(tmp_path: Path) -> None:
    """Verify node IDs containing commas (e.g. generic signatures) do not break path splitting."""
    db_path = tmp_path / "test_commas.db"
    db = IndexerDB(str(db_path))

    n_a = _make_node("pkg::Map<String, Int>::get", "get")
    n_b = _make_node("pkg::Pair<Foo, Bar>::build", "build")
    db.upsert_node(n_a)
    db.upsert_node(n_b)
    db.upsert_edge(
        Edge(
            from_node_id=n_a.id,
            to_node_id=n_b.id,
            relation_type="calls",
            call_line=10,
        )
    )

    path = db.find_path_recursive_cte(n_a.id, n_b.id)
    assert path is not None
    assert [n["id"] for n in path] == [n_a.id, n_b.id]


def test_recursive_cte_dense_cyclic_graph_early_termination(tmp_path: Path) -> None:
    """Verify shortest-path correctness, early termination, and bounded runtime on dense cycles."""
    db_path = tmp_path / "dense_cyclic.db"
    db = IndexerDB(str(db_path))

    num_nodes = 200
    out_degree = 8
    with db._get_conn() as conn:
        conn.executemany(
            (
                "INSERT INTO nodes (id, file_path, name, qualified_name, parent_id, kind, "
                "start_line, end_line, signature, docstring, decorators, visibility) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            ),
            [
                (
                    f"n_{i}",
                    "src/main.py",
                    f"func_{i}",
                    f"main.func_{i}",
                    None,
                    "function",
                    i + 1,
                    i + 2,
                    f"def func_{i}():",
                    "",
                    "[]",
                    "public",
                )
                for i in range(num_nodes)
            ],
        )
        conn.executemany(
            "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line) "
            "VALUES (?, ?, ?, ?)",
            [
                (f"n_{i}", f"n_{(i + k) % num_nodes}", "calls", k)
                for i in range(num_nodes)
                for k in range(1, out_degree + 1)
            ],
        )

    # 1-hop shortest path with cycles & multiple longer paths: should terminate after 1 BFS level
    t0 = time.perf_counter()
    with patch.object(db, "get_neighbors_batch", wraps=db.get_neighbors_batch) as spy_neighbors:
        path_1hop = db.find_path_recursive_cte("n_0", "n_1", max_depth=6)
    elapsed_1hop = time.perf_counter() - t0

    assert path_1hop is not None
    assert [n["id"] for n in path_1hop] == ["n_0", "n_1"]
    assert spy_neighbors.call_count == 1
    assert elapsed_1hop < 1.0

    # 3-hop shortest path (steps of up to +8 per hop: 0 -> 8 -> 16 -> 24)
    t0 = time.perf_counter()
    with patch.object(db, "get_neighbors_batch", wraps=db.get_neighbors_batch) as spy_neighbors:
        path_3hop = db.find_path_recursive_cte("n_0", "n_24", max_depth=6)
    elapsed_3hop = time.perf_counter() - t0

    assert path_3hop is not None
    assert len(path_3hop) == 4
    assert path_3hop[0]["id"] == "n_0"
    assert path_3hop[-1]["id"] == "n_24"
    assert spy_neighbors.call_count == 3
    assert elapsed_3hop < 1.0


def test_recursive_cte_reuses_single_connection(tmp_path: Path) -> None:
    """Verify find_path_recursive_cte opens at most one SQLite connection outside a scope."""
    db_path = tmp_path / "single_conn.db"
    db = IndexerDB(str(db_path))

    for i in range(4):
        db.upsert_node(_make_node(f"n_{i}", f"func_{i}"))
    for i in range(3):
        db.upsert_edge(
            Edge(from_node_id=f"n_{i}", to_node_id=f"n_{i + 1}", relation_type="calls", call_line=i)
        )

    with patch("vibetrace.indexer.db.sqlite3.connect", wraps=sqlite3.connect) as spy_connect:
        path = db.find_path_recursive_cte("n_0", "n_3", max_depth=6)

    assert path is not None
    assert [n["id"] for n in path] == ["n_0", "n_1", "n_2", "n_3"]
    assert spy_connect.call_count == 1


def test_recursive_cte_edge_cases(tmp_path: Path) -> None:
    """Verify max_depth<=0, empty allowed_relations, missing same-node, and control-char IDs."""
    db_path = tmp_path / "edge_cases.db"
    db = IndexerDB(str(db_path))

    n_ctrl_a = _make_node("pkg\x1fa::start", "start")
    n_ctrl_b = _make_node("pkg\x1fb::end", "end")
    db.upsert_node(n_ctrl_a)
    db.upsert_node(n_ctrl_b)
    db.upsert_edge(
        Edge(from_node_id=n_ctrl_a.id, to_node_id=n_ctrl_b.id, relation_type="imports", call_line=1)
    )

    # max_depth <= 0 returns None for distinct nodes
    assert db.find_path_recursive_cte(n_ctrl_a.id, n_ctrl_b.id, max_depth=0) is None
    assert db.find_path_recursive_cte(n_ctrl_a.id, n_ctrl_b.id, max_depth=-1) is None

    # Same node returns [node] even when max_depth=0, or None when missing
    same = db.find_path_recursive_cte(n_ctrl_a.id, n_ctrl_a.id, max_depth=0)
    assert same is not None
    assert [n["id"] for n in same] == [n_ctrl_a.id]
    assert db.find_path_recursive_cte("missing_node", "missing_node") is None

    # Empty allowed_relations list/tuple allows all relation types
    for empty_rels in ([], ()):
        path = db.find_path_recursive_cte(
            n_ctrl_a.id, n_ctrl_b.id, max_depth=2, allowed_relations=empty_rels
        )
        assert path is not None
        assert [n["id"] for n in path] == [n_ctrl_a.id, n_ctrl_b.id]
