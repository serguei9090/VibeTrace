"""Unit, integration, parity, and 50k-symbol benchmark tests for bounded graph slices."""

from __future__ import annotations

import json
import sqlite3
import time

import pytest

from tests.api_test_helpers import AuthenticatedTestClient
from vibetrace.indexer.db import Edge, IndexerDB, Node
from vibetrace.server_api import app

client = AuthenticatedTestClient(app)


def _reference_find_root_entry_points(
    nodes: list[dict],
    edges: list[dict],
    show_anonymous: bool = False,
) -> list[str]:
    """Exact Python mirror of frontend findRootEntryPoints (treeHierarchy.ts:L51-L146)."""

    def is_anon(node: dict) -> bool:
        name = node.get("name") or ""
        qname = node.get("qualified_name") or ""
        return (
            name.startswith("<anonymous")
            or "<anonymous" in qname
            or "<lambda>" in name
            or "<lambda>" in qname
        )

    candidate_nodes = nodes if show_anonymous else [n for n in nodes if not is_anon(n)]
    node_map = {n["id"]: n for n in candidate_nodes}

    in_deg: dict[str, int] = {}
    out_deg: dict[str, int] = {}
    out_edges: dict[str, list[str]] = {}

    for e in edges:
        if e.get("relation_type") == "defines":
            continue
        src = e["from_node_id"]
        tgt = e["to_node_id"]
        if src in node_map and tgt in node_map:
            out_deg[src] = out_deg.get(src, 0) + 1
            in_deg[tgt] = in_deg.get(tgt, 0) + 1
            out_edges.setdefault(src, []).append(tgt)

    endpoints = [n for n in candidate_nodes if n.get("kind") == "endpoint"]
    primary_names = {"main", "cli", "run", "app", "serve", "handler"}
    main_entrypoints = [
        n
        for n in candidate_nodes
        if n["name"].lower() in primary_names
        or n["name"].lower().endswith("_main")
        or n["name"].lower().endswith("_cli")
    ]
    natural_roots = [
        n
        for n in candidate_nodes
        if in_deg.get(n["id"], 0) == 0
        and out_deg.get(n["id"], 0) > 0
        and n.get("kind") not in ("variable", "module")
    ]

    selected_roots: list[str] = []
    endpoints_with_calls = [n for n in endpoints if out_deg.get(n["id"], 0) > 0]
    main_with_calls = [n for n in main_entrypoints if out_deg.get(n["id"], 0) > 0]
    natural_with_calls = [n for n in natural_roots if out_deg.get(n["id"], 0) > 0]

    for n in main_with_calls:
        if n["id"] not in selected_roots:
            selected_roots.append(n["id"])
        if len(selected_roots) >= 4:
            break

    for n in endpoints_with_calls:
        if n["id"] not in selected_roots:
            selected_roots.append(n["id"])
        if len(selected_roots) >= 8:
            break

    for n in natural_with_calls:
        if n["id"] not in selected_roots:
            selected_roots.append(n["id"])
        if len(selected_roots) >= 8:
            break

    if not selected_roots:
        for n in [*main_entrypoints, *endpoints, *natural_roots]:
            if n["id"] not in selected_roots:
                selected_roots.append(n["id"])
            if len(selected_roots) >= 8:
                break

    if not selected_roots:
        sorted_nodes = sorted(candidate_nodes, key=lambda n: -out_deg.get(n["id"], 0))
        return [n["id"] for n in sorted_nodes[:5]]

    final_ids: list[str] = list(selected_roots)
    seen = set(final_ids)
    for root_id in selected_roots:
        for c in out_edges.get(root_id, [])[:3]:
            if c not in seen:
                seen.add(c)
                final_ids.append(c)

    return final_ids


@pytest.fixture
def seeded_slice_db(monkeypatch, tmp_path):
    """Seeded multi-directory repository fixture covering entrypoints, callees, and docstrings."""
    db = IndexerDB(str(tmp_path / "slice_test.db"))

    nodes = [
        # 5 main/cli entrypoints (should cap at 4)
        Node(
            id="m1",
            name="main",
            qualified_name="app.main",
            kind="function",
            file_path="src/app/entry.py",
            start_line=1,
            end_line=20,
            docstring="Main CLI entrypoint docstring.",
        ),
        Node(
            id="m2",
            name="cli",
            qualified_name="app.cli",
            kind="function",
            file_path="src/app/cli.py",
            start_line=1,
            end_line=15,
            docstring="CLI runner docstring.",
        ),
        Node(
            id="m3",
            name="run_main",
            qualified_name="app.run_main",
            kind="function",
            file_path="src/app/runner.py",
            start_line=1,
            end_line=12,
        ),
        Node(
            id="m4",
            name="serve",
            qualified_name="app.serve",
            kind="function",
            file_path="src/app/server.py",
            start_line=1,
            end_line=18,
        ),
        Node(
            id="m5",
            name="handler",
            qualified_name="app.handler",
            kind="function",
            file_path="src/app/handler.py",
            start_line=1,
            end_line=10,
        ),
        # 2 endpoints
        Node(
            id="ep1",
            name="GET /api/users",
            qualified_name="api.get_users",
            kind="endpoint",
            file_path="src/api/users.py",
            start_line=10,
            end_line=30,
            docstring="Fetch users endpoint.",
        ),
        Node(
            id="ep2",
            name="POST /api/orders",
            qualified_name="api.create_order",
            kind="endpoint",
            file_path="src/api/orders.py",
            start_line=10,
            end_line=35,
        ),
        # 3 natural roots (0 callers, >0 callees)
        Node(
            id="nat1",
            name="sync_worker",
            qualified_name="jobs.sync_worker",
            kind="function",
            file_path="src/jobs/worker.py",
            start_line=1,
            end_line=25,
        ),
        Node(
            id="nat2",
            name="cleanup_job",
            qualified_name="jobs.cleanup_job",
            kind="function",
            file_path="src/jobs/cleanup.py",
            start_line=1,
            end_line=25,
        ),
        Node(
            id="nat3",
            name="extra_root",
            qualified_name="jobs.extra_root",
            kind="function",
            file_path="src/jobs/extra.py",
            start_line=1,
            end_line=25,
        ),
        # Callees (including 5 callees of m1 so 2 remain unrevealed!)
        Node(
            id="c1",
            name="init_config",
            qualified_name="core.init_config",
            kind="function",
            file_path="src/core/config.py",
            start_line=1,
            end_line=10,
            docstring="Initializes application configuration.",
        ),
        Node(
            id="c2",
            name="connect_db",
            qualified_name="core.connect_db",
            kind="function",
            file_path="src/core/db.py",
            start_line=1,
            end_line=10,
        ),
        Node(
            id="c3",
            name="start_http",
            qualified_name="core.start_http",
            kind="function",
            file_path="src/core/http.py",
            start_line=1,
            end_line=10,
        ),
        Node(
            id="c4",
            name="load_plugins",
            qualified_name="core.load_plugins",
            kind="function",
            file_path="src/core/plugins.py",
            start_line=1,
            end_line=10,
        ),
        Node(
            id="c5",
            name="warm_cache",
            qualified_name="core.warm_cache",
            kind="function",
            file_path="src/core/cache.py",
            start_line=1,
            end_line=10,
        ),
        # Deep 2nd-hop leaf (should not be in initial root slice)
        Node(
            id="leaf1",
            name="read_env",
            qualified_name="core.read_env",
            kind="function",
            file_path="src/core/env.py",
            start_line=1,
            end_line=5,
        ),
        # Anonymous symbol (excluded when show_anonymous=False)
        Node(
            id="anon1",
            name="<anonymous_1>",
            qualified_name="core.<anonymous_1>",
            kind="function",
            file_path="src/core/config.py",
            start_line=20,
            end_line=22,
        ),
    ]
    for n in nodes:
        db.upsert_node(n)

    edges = [
        # m1 calls 5 targets (only first 3 included in root slice -> 2 unrevealed callees)
        Edge(from_node_id="m1", to_node_id="c1", relation_type="calls", call_line=5),
        Edge(from_node_id="m1", to_node_id="c2", relation_type="calls", call_line=6),
        Edge(from_node_id="m1", to_node_id="c3", relation_type="calls", call_line=7),
        Edge(from_node_id="m1", to_node_id="c4", relation_type="calls", call_line=8),
        Edge(from_node_id="m1", to_node_id="c5", relation_type="calls", call_line=9),
        Edge(from_node_id="m1", to_node_id="anon1", relation_type="calls", call_line=10),
        # Defines edge should be ignored for degree/callee calculations
        Edge(from_node_id="m1", to_node_id="leaf1", relation_type="defines", call_line=2),
        # Other entrypoints
        Edge(from_node_id="m2", to_node_id="c1", relation_type="calls", call_line=4),
        Edge(from_node_id="m3", to_node_id="c2", relation_type="calls", call_line=4),
        Edge(from_node_id="m4", to_node_id="c3", relation_type="calls", call_line=4),
        Edge(from_node_id="m5", to_node_id="c4", relation_type="calls", call_line=4),
        Edge(from_node_id="ep1", to_node_id="c2", relation_type="calls", call_line=15),
        Edge(from_node_id="ep2", to_node_id="c3", relation_type="calls", call_line=15),
        Edge(from_node_id="nat1", to_node_id="c1", relation_type="calls", call_line=5),
        Edge(from_node_id="nat2", to_node_id="c2", relation_type="calls", call_line=5),
        Edge(from_node_id="nat3", to_node_id="c3", relation_type="calls", call_line=5),
        # 2nd hop
        Edge(from_node_id="c1", to_node_id="leaf1", relation_type="calls", call_line=3),
    ]
    for e in edges:
        db.upsert_edge(e)

    import vibetrace.server_api

    monkeypatch.setattr(vibetrace.server_api, "db", db)
    monkeypatch.setattr(vibetrace.server_api, "project_root", tmp_path)
    return db


def test_root_slice_parity_with_find_root_entry_points(seeded_slice_db):
    full = seeded_slice_db.get_graph_data(None)
    expected_ids = _reference_find_root_entry_points(
        full["nodes"], full["edges"], show_anonymous=False
    )

    resp = client.get("/api/graph?mode=roots")
    assert resp.status_code == 200
    data = resp.json()

    assert data["mode"] == "roots"
    assert data["total_nodes"] == len(full["nodes"])
    assert data["total_edges"] == len(full["edges"])
    assert data["root_node_ids"] == expected_ids
    assert [n["id"] for n in data["nodes"]] == expected_ids

    # Docstring must be omitted from bulk/slice payloads
    for node in data["nodes"]:
        assert "docstring" not in node

    # Verify m1 has 5 total callees (excluding anon1 & defines):
    # c1, c2, c3 are m1's direct callees and c4 is revealed via natural root m5 -> 1 unrevealed (c5)
    by_id = {n["id"]: n for n in data["nodes"]}
    assert by_id["m1"]["total_callees"] == 5
    assert by_id["m1"]["unrevealed_callees"] == 1
    assert by_id["m1"]["unrevealed_callers"] == 0

    # Verify c1 has 1 unrevealed callee (leaf1)
    assert by_id["c1"]["total_callees"] == 1
    assert by_id["c1"]["unrevealed_callees"] == 1


def test_root_slice_fallback_cycle_parity(monkeypatch, tmp_path):
    """When every node has callers and no main/endpoint exists, Fallback 2 matches JS."""
    db = IndexerDB(str(tmp_path / "cycle.db"))
    for i in range(7):
        db.upsert_node(
            Node(
                id=f"n{i}",
                name=f"worker_{i}",
                qualified_name=f"mod.worker_{i}",
                kind="function",
                file_path="mod.py",
                start_line=i + 1,
                end_line=i + 2,
            )
        )
    # Create a cycle plus extra outgoing edges on n3 so out-degree ordering is tested
    for i in range(7):
        db.upsert_edge(
            Edge(from_node_id=f"n{i}", to_node_id=f"n{(i + 1) % 7}", relation_type="calls")
        )
    db.upsert_edge(Edge(from_node_id="n3", to_node_id="n0", relation_type="calls"))
    db.upsert_edge(Edge(from_node_id="n3", to_node_id="n1", relation_type="calls"))

    import vibetrace.server_api

    monkeypatch.setattr(vibetrace.server_api, "db", db)
    monkeypatch.setattr(vibetrace.server_api, "project_root", tmp_path)

    full = db.get_graph_data(None)
    expected = _reference_find_root_entry_points(full["nodes"], full["edges"])
    resp = client.get("/api/graph?mode=roots")
    assert resp.status_code == 200
    assert [n["id"] for n in resp.json()["nodes"]] == expected
    assert resp.json()["nodes"][0]["id"] == "n3"


def test_slice_refresh_and_on_demand_neighbors_metadata(seeded_slice_db):
    # Slice refresh returns only requested existing nodes + induced edges + totals
    resp = client.get("/api/graph?mode=slice&node_ids=m1,c1,deleted_id")
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "slice"
    assert [n["id"] for n in data["nodes"]] == ["m1", "c1"]
    assert all("docstring" not in n for n in data["nodes"])
    assert len(data["edges"]) == 1
    assert data["edges"][0]["from_node_id"] == "m1"
    assert data["edges"][0]["to_node_id"] == "c1"
    assert data["total_nodes"] == 17

    # On-demand neighbors endpoint returns full center_node with docstring + neighbor counts
    nb_resp = client.get("/api/node/m1/neighbors?direction=down")
    assert nb_resp.status_code == 200
    nb = nb_resp.json()
    assert nb["center_node"]["docstring"] == "Main CLI entrypoint docstring."
    assert nb["center_node"]["total_callees"] == 5
    c1_nb = next(n for n in nb["nodes"] if n["id"] == "c1")
    assert c1_nb["total_callees"] == 1


def test_summary_packages_and_backward_compatibility(seeded_slice_db):
    # Summary mode for TreeSidebar (omits docstring and edges)
    sum_resp = client.get("/api/graph?mode=summary")
    assert sum_resp.status_code == 200
    sum_data = sum_resp.json()
    assert sum_data["mode"] == "summary"
    assert sum_data["edges"] == []
    assert sum_data["total_nodes"] == 17
    assert len(sum_data["nodes"]) == 16  # excludes anon1
    assert all("docstring" not in n for n in sum_data["nodes"])

    # Packages mode for Full Map view
    pkg_resp = client.get("/api/graph?mode=packages")
    assert pkg_resp.status_code == 200
    pkg_data = pkg_resp.json()
    assert pkg_data["mode"] == "packages"
    pkg_dirs = {p["dir"] for p in pkg_data["packages"]}
    assert {"src/app", "src/api", "src/jobs", "src/core"}.issubset(pkg_dirs)
    assert any(
        e["from_dir"] == "src/app" and e["to_dir"] == "src/core" for e in pkg_data["package_edges"]
    )

    # Backward compatibility: GET /api/graph with no mode returns full graph with docstring
    legacy_resp = client.get("/api/graph")
    assert legacy_resp.status_code == 200
    legacy_data = legacy_resp.json()
    assert len(legacy_data["nodes"]) == 17
    m1_legacy = next(n for n in legacy_data["nodes"] if n["id"] == "m1")
    assert m1_legacy["docstring"] == "Main CLI entrypoint docstring."

    # Backward compatibility: file_path filter still works
    fp_resp = client.get("/api/graph?file_path=src/app/entry.py")
    assert fp_resp.status_code == 200
    assert [n["id"] for n in fp_resp.json()["nodes"]] == ["m1"]


def test_root_slice_benchmark_50k_symbols(tmp_path):
    """Acceptance criteria: < 100 ms and < 100 KB on a 50,000-symbol SQLite index."""
    db_path = tmp_path / "bench_50k.db"
    db = IndexerDB(str(db_path))

    # Bulk insert 50,000 nodes + ~100,000 edges directly for fast fixture setup
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")
    # Temporarily disable FTS triggers during synthetic benchmark seeding
    conn.execute("DROP TRIGGER IF EXISTS nodes_ai")

    doc_padding = "Detailed symbol documentation for benchmark payload size testing. " * 10
    node_rows = []
    for i in range(50_000):
        kind = "endpoint" if i in (5, 15, 25, 35, 45, 55) else "function"
        name = "main" if i == 0 else ("cli" if i == 1 else f"sym_{i}")
        node_rows.append(
            (
                f"n{i}",
                name,
                f"pkg_{i // 500}.mod_{i // 50}.{name}",
                None,
                kind,
                f"src/pkg_{i // 500}/mod_{i // 50}.py",
                (i % 200) + 1,
                (i % 200) + 15,
                f"def {name}(x: int) -> int",
                doc_padding,
                "[]",
                "public",
                0.0,
            )
        )
    conn.executemany(
        """
        INSERT INTO nodes (
            id, name, qualified_name, parent_id, kind, file_path,
            start_line, end_line, signature, docstring, decorators, visibility, centrality
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        node_rows,
    )

    edge_rows = []
    for i in range(49_990):
        edge_rows.append((f"n{i}", f"n{i + 1}", "calls", 10, "exact"))
        if i % 2 == 0:
            edge_rows.append((f"n{i}", f"n{i + 2}", "calls", 12, "exact"))
    conn.executemany(
        "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line, confidence) "
        "VALUES (?, ?, ?, ?, ?)",
        edge_rows,
    )
    conn.commit()
    conn.close()

    # Warm-up + timed measurement of query + JSON encoding
    t0 = time.perf_counter()
    slice_data = db.get_root_slice_graph_data(show_anonymous=False)
    encoded = json.dumps(slice_data).encode("utf-8")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert slice_data["total_nodes"] == 50_000
    assert slice_data["total_edges"] == len(edge_rows)
    assert len(slice_data["nodes"]) <= 32
    assert len(encoded) < 100 * 1024, f"Payload too large: {len(encoded)} bytes"
    assert elapsed_ms < 100.0, f"Query + JSON encoding too slow: {elapsed_ms:.2f} ms"


def test_explain_query_plan_graph_slices_and_scoped_lookups(tmp_path):
    """Verify indexes, legacy idx_edges_from cleanup, and indexed EXPLAIN QUERY PLANs."""
    db_path = tmp_path / "eqp_graph.db"
    db = IndexerDB(str(db_path))

    # Simulate legacy DB with redundant idx_edges_from and verify _init_db drops it cleanly
    with db._get_conn() as conn:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_edges_from ON edges(from_node_id)")
    IndexerDB.invalidate_init_cache(db_path)
    db = IndexerDB(str(db_path))

    with db._get_conn() as conn:
        index_names = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name IS NOT NULL"
            ).fetchall()
        }
        assert "idx_edges_from" not in index_names
        assert {
            "idx_edges_to_from_rel",
            "idx_edges_from_to_rel",
            "idx_nodes_kind",
            "idx_nodes_suffix_main",
            "idx_nodes_suffix_cli",
            "idx_nodes_lower_name_centrality",
            "idx_nodes_file_path",
        }.issubset(index_names)

        plan_checks = [
            (
                "root_primary",
                "SELECT n.rowid AS _rowid, n.id FROM nodes n "
                "WHERE LOWER(n.name) IN (?, ?, ?, ?, ?, ?)",
                ("main", "cli", "run", "app", "serve", "handler"),
                "idx_nodes_lower_name_centrality",
                "SCAN n",
            ),
            (
                "root_main_suffix",
                "SELECT n.rowid AS _rowid, n.id FROM nodes n "
                "WHERE LOWER(SUBSTR(n.name, -5)) = '_main'",
                (),
                "idx_nodes_suffix_main",
                "SCAN nodes",
            ),
            (
                "root_cli_suffix",
                "SELECT n.rowid AS _rowid, n.id FROM nodes n "
                "WHERE LOWER(SUBSTR(n.name, -4)) = '_cli'",
                (),
                "idx_nodes_suffix_cli",
                "SCAN nodes",
            ),
            (
                "root_endpoint",
                "SELECT n.id FROM nodes n WHERE n.kind = 'endpoint' ORDER BY n.rowid",
                (),
                "idx_nodes_kind",
                "SCAN n",
            ),
            (
                "neighbor_out",
                """
                SELECT d.from_node_id, COUNT(*) AS total_cnt,
                       SUM(CASE WHEN d.to_node_id NOT IN (?, ?) THEN 1 ELSE 0 END)
                           AS unrevealed_cnt
                FROM (
                    SELECT DISTINCT e.from_node_id, e.to_node_id
                    FROM edges e
                    JOIN nodes t ON e.to_node_id = t.id
                    WHERE e.from_node_id IN (?, ?)
                      AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                ) d
                GROUP BY d.from_node_id
                """,
                ("n0", "n1", "n0", "n1"),
                "COVERING INDEX idx_edges_from_to_rel",
                "SCAN e",
            ),
            (
                "neighbor_in",
                """
                SELECT d.to_node_id, COUNT(*) AS total_cnt,
                       SUM(CASE WHEN d.from_node_id NOT IN (?, ?) THEN 1 ELSE 0 END)
                           AS unrevealed_cnt
                FROM (
                    SELECT DISTINCT e.to_node_id, e.from_node_id
                    FROM edges e
                    JOIN nodes s ON e.from_node_id = s.id
                    WHERE e.to_node_id IN (?, ?)
                      AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                ) d
                GROUP BY d.to_node_id
                """,
                ("n0", "n1", "n0", "n1"),
                "COVERING INDEX idx_edges_to_from_rel",
                "SCAN e",
            ),
            (
                "scoped_nodes",
                "SELECT * FROM nodes WHERE file_path = ? OR (file_path >= ? AND file_path < ?)",
                ("src/pkg", "src/pkg/", "src/pkg0"),
                "idx_nodes_file_path",
                "SCAN nodes",
            ),
            (
                "scoped_edges_from",
                "SELECT * FROM edges WHERE from_node_id IN (?, ?)",
                ("n0", "n1"),
                "idx_edges_from",
                "SCAN edges",
            ),
            (
                "scoped_edges_to",
                "SELECT * FROM edges WHERE to_node_id IN (?, ?)",
                ("n0", "n1"),
                "idx_edges_to",
                "SCAN edges",
            ),
        ]

        for label, sql, params, expected_idx, forbidden in plan_checks:
            plan = " | ".join(
                row["detail"]
                for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
            )
            assert expected_idx in plan, f"{label} missing {expected_idx!r}: {plan}"
            assert forbidden not in plan, f"{label} had unexpected full scan {forbidden!r}: {plan}"


def test_root_slice_parity_suffixes_mixed_case_and_high_fan_in_hub(tmp_path):
    """Verify root parity and SQL neighbor counts on high fan-in hubs and >400 visible_ids."""
    db_path = tmp_path / "hub_parity.db"
    db = IndexerDB(str(db_path))

    node_rows = [
        ("hub", "shared_hub", "core.shared_hub", "function", "src/core.py"),
        ("m_upper", "Main", "app.Main", "function", "src/app.py"),
        ("m_suffix", "worker_MAIN", "app.worker_MAIN", "function", "src/worker.py"),
        ("c_suffix", "admin_CLI", "app.admin_CLI", "function", "src/admin.py"),
        ("ep_1", "GET /health", "api.health", "endpoint", "src/api.py"),
        ("anon_caller", "<anonymous_0>", "core.<anonymous_0>", "function", "src/anon.py"),
        ("anon_callee", "<lambda>", "core.<lambda>", "function", "src/anon.py"),
    ]
    for i in range(520):
        node_rows.append(
            (
                f"caller_{i}",
                f"caller_{i}",
                f"callers.caller_{i}",
                "function",
                f"src/callers/c_{i // 50}.py",
            )
        )

    edge_rows = [
        ("m_upper", "hub", "calls", 1),
        ("m_suffix", "hub", "calls", 2),
        ("c_suffix", "hub", "calls", 3),
        ("ep_1", "hub", "calls", 4),
        # Duplicate edge to same target should only count once in distinct neighbor counts
        ("m_upper", "hub", "references", 5),
        # Defines edge must be excluded from neighbor counts
        ("hub", "caller_0", "defines", 6),
        # Valid outgoing callees from hub
        ("hub", "caller_1", "calls", 7),
        ("hub", "anon_callee", "calls", 8),
        # Anonymous incoming caller
        ("anon_caller", "hub", "calls", 9),
    ]
    for i in range(520):
        edge_rows.append((f"caller_{i}", "hub", "calls", 10))

    with db._get_conn() as conn:
        conn.executemany(
            "INSERT INTO nodes (id, name, qualified_name, kind, file_path) VALUES (?, ?, ?, ?, ?)",
            node_rows,
        )
        conn.executemany(
            "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line) "
            "VALUES (?, ?, ?, ?)",
            edge_rows,
        )
        # Insert dangling edges with FK checks off to verify JOIN nodes filtering
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line, confidence) "
            "VALUES ('hub', 'unresolved:missing_fn', 'calls', 11, 'inferred')"
        )
        conn.execute(
            "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line, confidence) "
            "VALUES ('unresolved:missing_src', 'hub', 'calls', 12, 'inferred')"
        )

    # 1. Parity with _reference_find_root_entry_points
    full = db.get_graph_data(None)
    for show_anon in (False, True):
        expected = _reference_find_root_entry_points(
            full["nodes"], full["edges"], show_anonymous=show_anon
        )
        got = db.get_root_slice_graph_data(show_anonymous=show_anon)
        assert [n["id"] for n in got["nodes"]] == expected
        assert got["root_node_ids"] == expected

    # 2. High fan-in hub neighbor counts across empty, small, and >_SQL_IN_CHUNK_SIZE visible_ids
    # Non-anonymous callers of hub: m_upper, m_suffix, c_suffix, ep_1 + 520 callers = 524
    # Anonymous callers of hub: +1 (anon_caller) = 525
    empty_counts = db.get_node_neighbor_counts(["hub"], show_anonymous=False, visible_ids=set())
    assert empty_counts["hub"] == {
        "total_callers": 524,
        "unrevealed_callers": 524,
        "total_callees": 1,
        "unrevealed_callees": 1,
    }

    small_vis = {"hub", "m_upper", "caller_0", "caller_1"}
    small_counts = db.get_node_neighbor_counts(["hub"], show_anonymous=False, visible_ids=small_vis)
    assert small_counts["hub"] == {
        "total_callers": 524,
        "unrevealed_callers": 521,  # m_upper, caller_0, caller_1 visible
        "total_callees": 1,
        "unrevealed_callees": 0,  # caller_1 visible
    }

    # Large visible_ids (> 400) exercises the disjoint chunk subtraction path
    large_vis = {f"caller_{i}" for i in range(450)} | {
        "hub",
        "m_upper",
        "anon_caller",
        "anon_callee",
    }
    large_counts = db.get_node_neighbor_counts(["hub"], show_anonymous=False, visible_ids=large_vis)
    assert large_counts["hub"] == {
        "total_callers": 524,
        "unrevealed_callers": 524 - 451,  # 450 caller_* + m_upper (anon_caller excluded)
        "total_callees": 1,
        "unrevealed_callees": 0,  # caller_1 is in large_vis
    }

    large_counts_anon = db.get_node_neighbor_counts(
        ["hub"], show_anonymous=True, visible_ids=large_vis
    )
    assert large_counts_anon["hub"] == {
        "total_callers": 525,
        "unrevealed_callers": 525 - 452,  # 450 caller_* + m_upper + anon_caller
        "total_callees": 2,
        "unrevealed_callees": 0,  # caller_1 + anon_callee
    }


def test_scoped_get_graph_data_prefix_edges_and_chunking(tmp_path):
    """Verify indexed prefix range, trailing slashes, sibling isolation, and chunked edge dedupe."""
    db = IndexerDB(str(tmp_path / "scoped_prefix.db"))

    # Create >400 nodes under src/pkg to exercise _SQL_IN_CHUNK_SIZE batching
    node_rows = [
        (f"p{i}", f"fn_{i}", f"pkg.fn_{i}", "function", f"src/pkg/mod_{i // 50}.py")
        for i in range(420)
    ]
    # Sibling paths that must NOT match directory prefix "src/pkg"
    for sid, fp in (
        ("sib_digit", "src/pkg0/a.py"),
        ("sib_num", "src/pkg2/a.py"),
        ("sib_under", "src/pkg_extra/a.py"),
        ("sib_dash", "src/pkg-v2/a.py"),
    ):
        node_rows.append((sid, sid, sid, "function", fp))

    # Intra-directory edges (must be deduplicated) + cross-directory edges
    edge_rows = [(f"p{i}", f"p{i + 1}", "calls") for i in range(419)]
    edge_rows.extend(
        [
            ("p0", "sib_digit", "calls"),
            ("sib_num", "p419", "calls"),
            # Unrelated edge between siblings (must not be returned)
            ("sib_digit", "sib_num", "calls"),
        ]
    )

    with db._get_conn() as conn:
        conn.executemany(
            "INSERT INTO nodes (id, name, qualified_name, kind, file_path) VALUES (?, ?, ?, ?, ?)",
            node_rows,
        )
        conn.executemany(
            "INSERT INTO edges (from_node_id, to_node_id, relation_type) VALUES (?, ?, ?)",
            edge_rows,
        )

    scoped = db.get_graph_data("src/pkg")
    scoped_trailing = db.get_graph_data("src/pkg/")

    assert len(scoped["nodes"]) == 420
    assert {n["id"] for n in scoped["nodes"]} == {f"p{i}" for i in range(420)}
    assert len(scoped["edges"]) == 421  # 419 intra-dir (deduplicated) + 2 cross-dir
    edge_ids = [e["id"] for e in scoped["edges"]]
    assert edge_ids == sorted(set(edge_ids))
    assert scoped == scoped_trailing


def test_graph_slice_and_scoped_benchmark_15k_nodes(tmp_path):
    """Verify 15,000-node latency for root slice (with high fan-in hub) and scoped graph queries."""
    db_path = tmp_path / "bench_15k.db"
    db = IndexerDB(str(db_path))

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")
    conn.execute("DROP TRIGGER IF EXISTS nodes_ai")

    node_rows = []
    for i in range(15_000):
        kind = "endpoint" if i in (5, 15, 25, 35, 45) else "function"
        name = (
            "main" if i == 0 else ("app_cli" if i == 1 else ("run_main" if i == 2 else f"sym_{i}"))
        )
        node_rows.append(
            (
                f"n{i}",
                name,
                f"pkg_{i // 300}.{name}",
                None,
                kind,
                f"src/pkg_{i // 300}/mod_{i // 50}.py",
                1,
                10,
                f"def {name}()",
                "",
                "[]",
                "public",
                0.0,
            )
        )
    conn.executemany(
        """
        INSERT INTO nodes (
            id, name, qualified_name, parent_id, kind, file_path,
            start_line, end_line, signature, docstring, decorators, visibility, centrality
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        node_rows,
    )

    edge_rows = []
    for i in range(14_990):
        edge_rows.append((f"n{i}", f"n{i + 1}", "calls", 5, "exact"))
        if i % 3 == 0:
            edge_rows.append((f"n{i}", "n1", "calls", 6, "exact"))
    conn.executemany(
        "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line, confidence) "
        "VALUES (?, ?, ?, ?, ?)",
        edge_rows,
    )
    conn.commit()
    conn.close()

    # Warm-up
    root_data = db.get_root_slice_graph_data(show_anonymous=False)
    scoped_data = db.get_graph_data("src/pkg_10")

    t0 = time.perf_counter()
    root_data = db.get_root_slice_graph_data(show_anonymous=False)
    root_ms = (time.perf_counter() - t0) * 1000.0

    t1 = time.perf_counter()
    scoped_data = db.get_graph_data("src/pkg_10")
    scoped_ms = (time.perf_counter() - t1) * 1000.0

    by_id = {n["id"]: n for n in root_data["nodes"]}
    assert "n1" in by_id
    assert by_id["n1"]["total_callers"] == 4997
    assert len(scoped_data["nodes"]) == 300
    assert root_ms < 100.0, f"15k get_root_slice_graph_data too slow: {root_ms:.2f} ms"
    assert scoped_ms < 50.0, f"15k scoped get_graph_data too slow: {scoped_ms:.2f} ms"
