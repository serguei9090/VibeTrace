"""Unit, parity, and regression tests for CoverageService scoped reverse call-graph queries."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.models import Edge, Node
from vibetrace.services.coverage_service import (
    CoverageGateReport,
    CoverageService,
    UntestedSymbol,
    _is_test_symbol_or_file,
    _parse_external_line_coverage,
    load_quality_gate_config,
)


def _fn(
    nid: str,
    name: str,
    file_path: str,
    start_line: int = 1,
    end_line: int = 5,
    kind: Literal["function", "method", "class"] = "function",
) -> Node:
    return Node(
        id=nid,
        name=name,
        qualified_name=name,
        kind=kind,
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
    )


def _reference_full_graph_eval(
    db: IndexerDB,
    project_root: Path,
    scope: str,
    changed_files: set[str],
    file_ranges: dict[str, list[tuple[int, int]]],
    min_coverage: float | None = None,
    enforce: bool = False,
) -> CoverageGateReport:
    """Reference implementation matching the original full-graph forward 3-hop BFS semantics."""
    cfg_min, cfg_enforce = load_quality_gate_config(project_root)
    threshold = min_coverage if min_coverage is not None else cfg_min
    enforced = enforce or cfg_enforce

    with db._get_conn() as conn:
        node_rows = conn.execute(
            "SELECT id, name, kind, file_path, start_line, end_line FROM nodes "
            "WHERE kind IN ('function', 'method')"
        ).fetchall()
        edge_rows = conn.execute(
            "SELECT from_node_id, to_node_id FROM edges WHERE relation_type = 'calls'"
        ).fetchall()

    node_by_id: dict[str, dict] = {}
    test_node_ids: set[str] = set()
    for r in node_rows:
        nid, name, kind, fp, s_ln, e_ln = (
            r[0],
            r[1],
            r[2],
            (r[3] or "").replace("\\", "/"),
            r[4] or 1,
            r[5] or 1,
        )
        info = {
            "id": nid,
            "name": name or "",
            "kind": kind,
            "file_path": fp,
            "start_line": s_ln,
            "end_line": e_ln,
        }
        node_by_id[nid] = info
        if _is_test_symbol_or_file(info["name"], fp):
            test_node_ids.add(nid)

    callees_by_src: dict[str, set[str]] = {}
    for src_id, tgt_id in edge_rows:
        callees_by_src.setdefault(src_id, set()).add(tgt_id)

    covered_ids: set[str] = set(test_node_ids)
    frontier: set[str] = set(test_node_ids)
    for _ in range(3):
        next_frontier: set[str] = set()
        for u in frontier:
            for v in callees_by_src.get(u, ()):
                if v not in covered_ids:
                    covered_ids.add(v)
                    next_frontier.add(v)
        if not next_frontier:
            break
        frontier = next_frontier

    covered_names: set[str] = {node_by_id[nid]["name"] for nid in covered_ids if nid in node_by_id}

    target_nodes: list[dict] = []
    for info in node_by_id.values():
        fp = info["file_path"]
        name = info["name"]
        if not fp or _is_test_symbol_or_file(name, fp) or name.startswith("_"):
            continue
        if scope != "full":
            if not changed_files or fp not in changed_files:
                continue
            ranges = file_ranges.get(fp)
            if ranges and not any(
                info["start_line"] <= r_e and info["end_line"] >= r_s for r_s, r_e in ranges
            ):
                continue
        target_nodes.append(info)

    tested_count = 0
    untested: list[UntestedSymbol] = []
    for info in target_nodes:
        if info["id"] in covered_ids or info["name"] in covered_names:
            tested_count += 1
        else:
            untested.append(
                UntestedSymbol(
                    symbol=info["name"],
                    file_path=info["file_path"],
                    start_line=info["start_line"],
                )
            )

    total_targets = len(target_nodes)
    ast_pct = round((tested_count / total_targets) * 100.0, 1) if total_targets > 0 else None
    line_pct, ext_src = _parse_external_line_coverage(project_root, changed_files, file_ranges)
    if line_pct is not None and ext_src:
        effective_pct: float | None = line_pct
        cov_source = f"hybrid (ast + {ext_src})"
    else:
        effective_pct = ast_pct
        cov_source = "ast_call_graph"

    gate_passed = True
    if effective_pct is None:
        gate_status = "N/A"
    elif effective_pct < threshold:
        gate_status = "FAILED" if enforced else "ADVISORY"
        if enforced and total_targets > 0:
            gate_passed = False
    else:
        gate_status = "PASSED"

    return CoverageGateReport(
        threshold_pct=threshold,
        enforced=enforced,
        passed=gate_passed,
        status=gate_status,
        total_target_symbols=total_targets,
        tested_symbols_count=tested_count,
        ast_symbol_coverage_pct=ast_pct,
        line_coverage_pct=line_pct,
        effective_coverage_pct=effective_pct,
        coverage_source=cov_source,
        untested_symbols=untested,
    )


def _build_rich_graph(tmp_path: Path) -> IndexerDB:
    db = IndexerDB(str(tmp_path / "vibetrace.db"))
    nodes = [
        # Test entrypoints
        _fn("t_direct", "test_direct", "tests/test_app.py", 1, 5),
        _fn("t_chain", "test_chain", "tests/test_app.py", 10, 15),
        _fn("t_cycle", "test_cycle", "tests/test_app.py", 20, 25),
        _fn("t_sibling_0hop", "zero_hop_name", "tests/test_app.py", 30, 35),
        _fn("t_sibling_call", "test_sibling_call", "tests/test_app.py", 40, 45),
        _fn("t_via_class", "test_via_class", "tests/test_app.py", 50, 55),
        # Hop chain targets in src/app.py
        _fn("hop1", "fn_hop1", "src/app.py", 1, 10),
        _fn("hop2", "fn_hop2", "src/app.py", 12, 20),
        _fn("hop3", "fn_hop3", "src/app.py", 22, 30),
        _fn("hop4", "fn_hop4_uncovered", "src/app.py", 32, 40),
        _fn("priv", "_private_helper", "src/app.py", 42, 50),
        # Cycles in src/cycles.py
        _fn("cyc_cov_a", "cyc_covered_a", "src/cycles.py", 1, 10),
        _fn("cyc_cov_b", "cyc_covered_b", "src/cycles.py", 12, 20),
        _fn("cyc_uncov_a", "cyc_uncovered_a", "src/cycles.py", 22, 30),
        _fn("cyc_uncov_b", "cyc_uncovered_b", "src/cycles.py", 32, 40),
        # Same-name siblings in src/siblings.py and src/other.py
        _fn("sib_target_0hop", "zero_hop_name", "src/siblings.py", 1, 10),
        _fn("sib_target_other", "shared_method", "src/siblings.py", 12, 20, kind="method"),
        _fn("sib_covered_other", "shared_method", "src/other.py", 1, 10, kind="method"),
        _fn("sib_uncovered", "orphan_fn", "src/siblings.py", 22, 30),
        # Intermediate non-function node in call chain
        _fn("cls_bridge", "BridgeClass", "src/bridge.py", 1, 5, kind="class"),
        _fn("via_class_target", "fn_via_class", "src/bridge.py", 10, 20),
        # Windows backslash path row
        _fn("win_cov", "win_covered", "src\\win_mod.py", 1, 10),
        _fn("win_uncov", "win_uncovered", "src\\win_mod.py", 12, 20),
    ]
    for n in nodes:
        db.upsert_node(n)

    edges = [
        # 1-hop direct
        Edge(from_node_id="t_direct", to_node_id="hop1", relation_type="calls"),
        # 2-hop, 3-hop, and 4-hop chain: t_chain -> hop1 -> hop2 -> hop3 -> hop4
        Edge(from_node_id="t_chain", to_node_id="hop1", relation_type="calls"),
        Edge(from_node_id="hop1", to_node_id="hop2", relation_type="calls"),
        Edge(from_node_id="hop2", to_node_id="hop3", relation_type="calls"),
        Edge(from_node_id="hop3", to_node_id="hop4", relation_type="calls"),
        # Non-calls edge to hop4 should be ignored
        Edge(from_node_id="t_direct", to_node_id="hop4", relation_type="references"),
        # Covered cycle: t_cycle -> cyc_cov_a <-> cyc_cov_b
        Edge(from_node_id="t_cycle", to_node_id="cyc_cov_a", relation_type="calls"),
        Edge(from_node_id="cyc_cov_a", to_node_id="cyc_cov_b", relation_type="calls"),
        Edge(from_node_id="cyc_cov_b", to_node_id="cyc_cov_a", relation_type="calls"),
        # Uncovered cycle: cyc_uncov_a <-> cyc_uncov_b
        Edge(from_node_id="cyc_uncov_a", to_node_id="cyc_uncov_b", relation_type="calls"),
        Edge(from_node_id="cyc_uncov_b", to_node_id="cyc_uncov_a", relation_type="calls"),
        # Same-name sibling covered in another file
        Edge(from_node_id="t_sibling_call", to_node_id="sib_covered_other", relation_type="calls"),
        # Chain through non-function node
        Edge(from_node_id="t_via_class", to_node_id="cls_bridge", relation_type="calls"),
        Edge(from_node_id="cls_bridge", to_node_id="via_class_target", relation_type="calls"),
        # Windows backslash file
        Edge(from_node_id="t_direct", to_node_id="win_cov", relation_type="calls"),
    ]
    for e in edges:
        db.upsert_edge(e)
    return db


def test_scoped_reverse_parity_hops_cycles_siblings_and_ranges(tmp_path: Path) -> None:
    """Verifies exact parity between scoped reverse CTE and full-graph forward BFS."""
    db = _build_rich_graph(tmp_path)

    scenarios: list[tuple[str, set[str], dict[str, list[tuple[int, int]]]]] = [
        # 1-hop, 2-hop, 3-hop covered; 4-hop uncovered; private excluded
        ("changed", {"src/app.py"}, {}),
        # Cycles (covered and uncovered)
        ("changed", {"src/cycles.py"}, {}),
        # Same-name covered_names (0-hop test name match + 1-hop sibling in other file)
        ("changed", {"src/siblings.py"}, {}),
        # Non-function intermediate node in call chain
        ("changed", {"src/bridge.py"}, {}),
        # Windows backslash rows matched via forward-slash changed_files
        ("changed", {"src/win_mod.py"}, {}),
        # Multi-file diff preserving exact rowid ordering of untested_symbols
        ("changed", {"src/siblings.py", "src/app.py", "src/cycles.py", "src/win_mod.py"}, {}),
        # file_ranges overlap filtering (inside, partial overlap, outside)
        ("changed", {"src/app.py"}, {"src/app.py": [(1, 3), (35, 36)]}),
        ("changed", {"src/app.py"}, {"src/app.py": [(100, 120)]}),
        # Empty diff
        ("changed", set(), {}),
        # Non-existent file
        ("changed", {"src/does_not_exist.py"}, {}),
        # Test-only diff
        ("changed", {"tests/test_app.py"}, {}),
        # Full scope parity
        ("full", set(), {}),
    ]

    for scope, changed_files, file_ranges in scenarios:
        actual = CoverageService.evaluate_coverage_gate(
            db=db,
            project_root=tmp_path,
            scope=scope,
            changed_files=changed_files,
            file_ranges=file_ranges,
            min_coverage=80.0,
            enforce=True,
        )
        expected = _reference_full_graph_eval(
            db=db,
            project_root=tmp_path,
            scope=scope,
            changed_files=changed_files,
            file_ranges=file_ranges,
            min_coverage=80.0,
            enforce=True,
        )
        assert actual == expected, f"Mismatch for scope={scope}, files={changed_files}"

    # Spot-check semantic expectations explicitly
    app_report = CoverageService.evaluate_coverage_gate(
        db=db,
        project_root=tmp_path,
        scope="changed",
        changed_files={"src/app.py"},
        file_ranges={},
    )
    assert app_report.total_target_symbols == 4
    assert app_report.tested_symbols_count == 3
    assert [u.symbol for u in app_report.untested_symbols] == ["fn_hop4_uncovered"]

    sib_report = CoverageService.evaluate_coverage_gate(
        db=db,
        project_root=tmp_path,
        scope="changed",
        changed_files={"src/siblings.py"},
        file_ranges={},
    )
    assert sib_report.total_target_symbols == 3
    assert sib_report.tested_symbols_count == 2
    assert [u.symbol for u in sib_report.untested_symbols] == ["orphan_fn"]


def test_scoped_reverse_parity_with_coverage_xml_override(tmp_path: Path) -> None:
    """Verifies hybrid coverage.xml override parity for both non-empty and empty diffs."""
    db = _build_rich_graph(tmp_path)
    (tmp_path / "coverage.xml").write_text(
        "<coverage><packages><package><classes>"
        '<class filename="src/app.py">'
        '<lines><line number="1" hits="1"/><line number="35" hits="1"/></lines>'
        "</class>"
        "</classes></package></packages></coverage>",
        encoding="utf-8",
    )

    for scope, changed_files in [
        ("changed", {"src/app.py"}),
        ("changed", set()),
        ("full", set()),
    ]:
        actual = CoverageService.evaluate_coverage_gate(
            db=db,
            project_root=tmp_path,
            scope=scope,
            changed_files=changed_files,
            file_ranges={},
            min_coverage=80.0,
            enforce=True,
        )
        expected = _reference_full_graph_eval(
            db=db,
            project_root=tmp_path,
            scope=scope,
            changed_files=changed_files,
            file_ranges={},
            min_coverage=80.0,
            enforce=True,
        )
        assert actual == expected
        assert actual.coverage_source == "hybrid (ast + coverage.xml)"
        assert actual.line_coverage_pct == 100.0
        assert actual.passed is True


def test_empty_changed_files_executes_zero_sqlite_queries(tmp_path: Path) -> None:
    """Regression test: scope='changed' with empty changed_files runs zero nodes/edges queries."""
    db = _build_rich_graph(tmp_path)
    executed_sql: list[str] = []
    orig_get_conn = db._get_conn

    @contextmanager
    def traced_get_conn():
        with orig_get_conn() as conn:
            conn.set_trace_callback(executed_sql.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    db._get_conn = traced_get_conn  # type: ignore[method-assign]

    report = CoverageService.evaluate_coverage_gate(
        db=db,
        project_root=tmp_path,
        scope="changed",
        changed_files=set(),
        file_ranges={},
    )
    assert report.total_target_symbols == 0
    assert report.status == "N/A"
    assert report.passed is True
    assert executed_sql == []


def test_no_eligible_targets_skips_edge_queries(tmp_path: Path) -> None:
    """When changed_files has only private/test/out-of-range symbols, edges table is not queried."""
    db = _build_rich_graph(tmp_path)
    executed_sql: list[str] = []
    orig_get_conn = db._get_conn

    @contextmanager
    def traced_get_conn():
        with orig_get_conn() as conn:
            conn.set_trace_callback(executed_sql.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    db._get_conn = traced_get_conn  # type: ignore[method-assign]

    report = CoverageService.evaluate_coverage_gate(
        db=db,
        project_root=tmp_path,
        scope="changed",
        changed_files={"tests/test_app.py"},
        file_ranges={},
    )
    assert report.total_target_symbols == 0
    assert report.status == "N/A"
    assert any("FROM nodes" in sql for sql in executed_sql)
    assert not any("edges" in sql for sql in executed_sql)


def test_large_changed_files_chunking_over_sqlite_bind_limit(tmp_path: Path) -> None:
    """Verifies chunking safely handles diffs exceeding SQLite's bind parameter limit (> 1,000)."""
    db = IndexerDB(str(tmp_path / "chunk.db"))
    num_files = 1_100
    changed_files: set[str] = set()

    with db._get_conn() as conn:
        conn.execute(
            "INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line) "
            "VALUES ('t0', 'test_many', 'test_many', 'function', 'tests/test_many.py', 1, 5)"
        )
        node_rows = []
        edge_rows = []
        for i in range(num_files):
            fp = f"src/pkg/mod_{i}.py"
            changed_files.add(fp)
            nid = f"fn_{i}"
            node_rows.append((nid, f"func_{i}", f"func_{i}", "function", fp, 1, 5))
            if i % 2 == 0:
                edge_rows.append(("t0", nid, "calls"))
        conn.executemany(
            "INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            node_rows,
        )
        conn.executemany(
            "INSERT INTO edges (from_node_id, to_node_id, relation_type) VALUES (?, ?, ?)",
            edge_rows,
        )
        conn.commit()

    actual = CoverageService.evaluate_coverage_gate(
        db=db,
        project_root=tmp_path,
        scope="changed",
        changed_files=changed_files,
        file_ranges={},
    )
    expected = _reference_full_graph_eval(
        db=db,
        project_root=tmp_path,
        scope="changed",
        changed_files=changed_files,
        file_ranges={},
    )
    assert actual == expected
    assert actual.total_target_symbols == num_files
    assert actual.tested_symbols_count == num_files // 2
