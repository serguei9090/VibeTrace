"""Tests for architectural split detection, code hashing, TOML baseline, and triage audit."""

from __future__ import annotations

import argparse
import hashlib
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.api_test_helpers import AuthenticatedTestClient as TestClient
from vibetrace.cli_audit import cmd_audit_splits
from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.main import index_file
from vibetrace.mcp.schemas import ApproveSplitInput, AuditSplitsInput, ResponseFormat
from vibetrace.mcp.server import vibetrace_approve_split, vibetrace_audit_splits
from vibetrace.server_api import app
from vibetrace.services.split_audit_service import (
    FileLinesCache,
    audit_splits,
    compute_symbol_code_hash,
    load_split_baseline,
    record_split_approval,
    save_split_baseline,
    scan_architectural_splits,
)


@pytest.fixture
def temp_project(tmp_path: Path):
    """Fixture providing a mock project directory structure."""
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True)
    sample_file = src_dir / "service.py"
    sample_file.write_text(
        "def dispatch(event):\n    # handler logic\n    call_a()\n    call_b()\n",
        encoding="utf-8",
    )
    return tmp_path


def test_compute_symbol_code_hash(temp_project: Path):
    file_rel = "src/service.py"
    # Compute initial hash
    h1 = compute_symbol_code_hash(file_rel, 1, 4, temp_project)
    assert len(h1) == 64

    # Whitespace indentation/empty line change should not alter hash
    sample_file = temp_project / "src" / "service.py"
    sample_file.write_text(
        "\n\ndef dispatch(event):\n\n    # handler logic\n    call_a()\n    call_b()\n\n",
        encoding="utf-8",
    )
    h2 = compute_symbol_code_hash(file_rel, 1, 8, temp_project)
    assert h1 == h2

    # Actual code change should alter hash
    sample_file.write_text(
        "def dispatch(event):\n    call_c()\n",
        encoding="utf-8",
    )
    h3 = compute_symbol_code_hash(file_rel, 1, 2, temp_project)
    assert h1 != h3


def test_baseline_save_and_load(temp_project: Path):
    splits = [
        {
            "symbol": "router_dispatch",
            "qualified_name": "AppRouter.dispatch",
            "file_path": "src/router.py",
            "status": "approved",
            "code_hash": "a" * 64,
            "branches_count": 3,
            "branches": ["handler_a", "handler_b", "handler_c"],
            "rationale": "Verified event bus routing",
            "reviewed_by": "lead_dev",
            "reviewed_at": "2026-10-30T00:00:00Z",
        }
    ]

    toml_path = save_split_baseline(temp_project, splits)
    assert toml_path.is_file()

    loaded = load_split_baseline(temp_project)
    assert "router_dispatch" in loaded
    assert "AppRouter.dispatch" in loaded
    rec = loaded["router_dispatch"]
    assert rec["code_hash"] == "a" * 64
    assert rec["status"] == "approved"
    assert len(rec["branches"]) == 3


def test_record_split_approval_helper(temp_project: Path):
    record_split_approval(
        project_root=temp_project,
        symbol="process_item",
        qualified_name="Worker.process_item",
        file_path="src/worker.py",
        code_hash="b" * 64,
        branches=["storage_save", "metrics_emit"],
        status="approved",
        rationale="Unit verified",
    )

    baseline = load_split_baseline(temp_project)
    assert "process_item" in baseline
    assert baseline["process_item"]["code_hash"] == "b" * 64
    assert baseline["process_item"]["status"] == "approved"


def test_split_audit_lifecycle(temp_project: Path):
    db_file = temp_project / ".vibetrace.db"
    db = IndexerDB(str(db_file))

    # Seed nodes and edges representing a cross-module split
    with db._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('fn1', 'handle_request', 'handle_request', 'function', 'src/service.py', 1, 4),
            ('fn2', 'validate_auth', 'validate_auth', 'function', 'src/auth.py', 10, 20),
            ('fn3', 'query_db', 'query_db', 'function', 'src/db.py', 15, 30);
            """
        )
        conn.execute(
            """
            INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line)
            VALUES
            ('fn1', 'fn2', 'calls', 2),
            ('fn1', 'fn3', 'calls', 3);
            """
        )

    # 1. Unapproved initial state
    rep1 = audit_splits(db, temp_project)
    assert rep1.total_splits == 1
    assert rep1.new_unapproved_count == 1
    split = rep1.splits[0]
    assert split.symbol == "handle_request"
    assert split.status == "NEW_UNAPPROVED"
    assert split.branches_count == 2

    # 2. Record approval
    record_split_approval(
        project_root=temp_project,
        symbol=split.symbol,
        qualified_name=split.qualified_name,
        file_path=split.file_path,
        code_hash=split.code_hash,
        branches=[b.target_name for b in split.branches],
        status="approved",
    )

    # 3. Verified state
    rep2 = audit_splits(db, temp_project)
    assert rep2.approved_count == 1
    assert rep2.splits[0].status == "APPROVED"

    # 4. Modify code to trigger MODIFIED_CODE state
    (temp_project / "src" / "service.py").write_text(
        "def handle_request():\n    # modified body\n    return False\n",
        encoding="utf-8",
    )
    rep3 = audit_splits(db, temp_project)
    assert rep3.modified_count == 1
    assert rep3.splits[0].status == "MODIFIED_CODE"


def test_server_api_splits(temp_project: Path, monkeypatch: pytest.MonkeyPatch):
    db_dir = temp_project / ".vibetrace"
    db_dir.mkdir(parents=True, exist_ok=True)
    db = IndexerDB(str(db_dir / "graph.db"))
    index_file(
        db, str(temp_project / "src" / "service.py"), project_root=temp_project, verbose=False
    )

    monkeypatch.setenv("VIBETRACE_PROJECT_ROOT", str(temp_project))
    monkeypatch.setattr("vibetrace.server_api.db", db)
    monkeypatch.setattr("vibetrace.server_api.project_root", temp_project)
    client = TestClient(app)

    # Test audit endpoint
    res = client.get("/api/splits/audit")
    assert res.status_code == 200
    data = res.json()
    assert "total_splits" in data
    assert "splits" in data

    # Test approve endpoint
    approve_payload = {
        "symbol": "test_symbol_approval",
        "qualified_name": "test_symbol_approval",
        "file_path": "src/vibetrace/dummy.py",
        "code_hash": "c" * 64,
        "branches": ["branch1", "branch2"],
        "status": "approved",
        "rationale": "Automated test verification",
        "reviewed_by": "pytest",
    }
    post_res = client.post("/api/splits/approve", json=approve_payload)
    assert post_res.status_code == 200
    assert post_res.json()["status"] == "ok"
    assert (temp_project / ".vibetrace" / "splits.toml").is_file()


def test_cli_audit_splits_json(temp_project: Path):
    args = argparse.Namespace(
        path=str(temp_project),
        root=str(temp_project),
        symbol=None,
        ci=False,
        strict=False,
        json=True,
        no_sync=True,
    )
    code = cmd_audit_splits(args)
    assert code == 0


@pytest.mark.asyncio
async def test_mcp_splits_tools(temp_project: Path):
    db_dir = temp_project / ".vibetrace"
    db_dir.mkdir(parents=True, exist_ok=True)
    db = IndexerDB(str(db_dir / "graph.db"))
    index_file(
        db, str(temp_project / "src" / "service.py"), project_root=temp_project, verbose=False
    )

    # Test audit tool
    audit_inp = AuditSplitsInput(
        scope_path=str(temp_project),
        response_format=ResponseFormat.JSON,
    )
    audit_res = await vibetrace_audit_splits(audit_inp)
    assert "total_splits" in audit_res

    # Test approve tool
    approve_inp = ApproveSplitInput(
        symbol="mcp_test_split",
        code_hash="d" * 64,
        file_path="src/mcp_test.py",
        branches=["b1", "b2"],
        scope_path=str(temp_project),
        response_format=ResponseFormat.JSON,
    )
    approve_res = await vibetrace_approve_split(approve_inp)
    assert "status" in approve_res
    assert (temp_project / ".vibetrace" / "splits.toml").is_file()


def test_split_audit_ignores_references_and_duplicate_calls_to_same_target(temp_project: Path):
    """Ensure type references and repeated calls to the same function do not trigger splits."""
    db = IndexerDB(str(temp_project / ".vibetrace_noref.db"))
    with db._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('fn_main', 'process', 'process', 'function', 'src/service.py', 1, 4),
            ('fn_log', 'log_info', 'log_info', 'function', 'src/logger.py', 1, 5),
            ('cls_dto', 'OrderDTO', 'OrderDTO', 'class', 'src/models.py', 1, 10);
            """
        )
        conn.execute(
            """
            INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line)
            VALUES
            ('fn_main', 'fn_log', 'calls', 2),
            ('fn_main', 'fn_log', 'calls', 3),
            ('fn_main', 'cls_dto', 'references', 1);
            """
        )
    rep = audit_splits(db, temp_project)
    assert rep.total_splits == 0


def test_split_audit_configurable_max_lines_and_margin(temp_project: Path):
    """Ensure [splits] max_lines/margin defaults (600/100), config, approved_files & overrides."""
    src_dir = temp_project / "src"
    (src_dir / "small.py").write_text("x = 1\n" * 40, encoding="utf-8")
    (src_dir / "margin_file.py").write_text("x = 1\n" * 70, encoding="utf-8")
    (src_dir / "monolith_file.py").write_text("x = 1\n" * 120, encoding="utf-8")

    db = IndexerDB(str(temp_project / ".vibetrace_lines.db"))
    with db._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('n1', 'f_small', 'f_small', 'function', 'src/small.py', 1, 5),
            ('n2', 'f_margin', 'f_margin', 'function', 'src/margin_file.py', 1, 5),
            ('n3', 'f_mono', 'f_mono', 'function', 'src/monolith_file.py', 1, 5);
            """
        )

    # Defaults without [splits] section
    rep_def = audit_splits(db, temp_project)
    assert rep_def.max_lines == 600
    assert rep_def.margin == 100

    (temp_project / ".vibetrace.toml").write_text(
        '[splits]\nmax_lines = 50\nmargin = 30\napproved_files = ["src/monolith_file.py"]\n',
        encoding="utf-8",
    )

    rep_cfg = audit_splits(db, temp_project)
    assert rep_cfg.max_lines == 50
    assert rep_cfg.margin == 30
    statuses = {ov.file_path: ov.status for ov in rep_cfg.oversized_files}
    assert "src/small.py" not in statuses
    assert statuses["src/margin_file.py"] == "MARGIN_WARNING"
    assert statuses["src/monolith_file.py"] == "APPROVED"

    rep_override = audit_splits(db, temp_project, max_lines=100, margin=10)
    assert rep_override.max_lines == 100
    assert rep_override.margin == 10
    statuses_ov = {ov.file_path: ov.status for ov in rep_override.oversized_files}
    assert "src/margin_file.py" not in statuses_ov
    assert statuses_ov["src/monolith_file.py"] == "APPROVED"


def test_split_audit_uses_constant_sql_select_queries(temp_project: Path):
    """Ensure scan_architectural_splits uses 1 SELECT and audit_splits uses constant SELECTs."""
    src_dir = temp_project / "src"
    for mod_idx in range(5):
        body_lines = [f"def fn_{mod_idx}_{fn_idx}():\n    return {fn_idx}\n" for fn_idx in range(4)]
        (src_dir / f"mod_{mod_idx}.py").write_text("\n".join(body_lines), encoding="utf-8")

    db = IndexerDB(str(temp_project / ".vibetrace_queries.db"))
    with db._get_conn() as conn:
        for mod_idx in range(5):
            rel = f"src/mod_{mod_idx}.py"
            conn.execute(
                "INSERT INTO indexed_files (file_path, content_hash, updated_at) VALUES (?, ?, ?)",
                (rel, f"hash_{mod_idx}", 1),
            )
            for fn_idx in range(4):
                start = fn_idx * 3 + 1
                conn.execute(
                    """
                    INSERT INTO nodes (
                        id, name, qualified_name, kind, file_path, start_line, end_line
                    )
                    VALUES (?, ?, ?, 'function', ?, ?, ?)
                    """,
                    (
                        f"n_{mod_idx}_{fn_idx}",
                        f"fn_{mod_idx}_{fn_idx}",
                        f"mod_{mod_idx}.fn_{mod_idx}_{fn_idx}",
                        rel,
                        start,
                        start + 1,
                    ),
                )
        # Connect all 20 functions to 2 targets in 2 other modules
        for mod_idx in range(5):
            t1 = f"n_{(mod_idx + 1) % 5}_0"
            t2 = f"n_{(mod_idx + 2) % 5}_0"
            for fn_idx in range(4):
                src_id = f"n_{mod_idx}_{fn_idx}"
                conn.execute(
                    "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line) "
                    "VALUES (?, ?, 'calls', 1), (?, ?, 'calls', 2)",
                    (src_id, t1, src_id, t2),
                )

    select_queries: list[str] = []
    orig_get_conn = db._get_conn

    @contextmanager
    def traced_get_conn():
        with orig_get_conn() as conn:
            conn.set_trace_callback(
                lambda sql: select_queries.append(sql)
                if sql.lstrip().upper().startswith("SELECT")
                else None
            )
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    db._get_conn = traced_get_conn  # type: ignore[method-assign]

    splits = scan_architectural_splits(db, temp_project)
    assert len(splits) == 20
    assert len(select_queries) == 1

    select_queries.clear()
    report = audit_splits(db, temp_project)
    assert report.total_splits == 20
    assert len(select_queries) == 3


def test_split_audit_reads_each_file_at_most_once_and_detects_edits(
    temp_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """Ensure audit_splits reads each source file once per call and still detects later edits."""
    src_dir = temp_project / "src"
    multi_file = src_dir / "multi.py"
    multi_lines = []
    for idx in range(4):
        multi_lines.extend(
            [
                f"def split_fn_{idx}():",
                f"    step = {idx}",
                "    target_a()",
                "    target_b()",
                "",
            ]
        )
    multi_file.write_text("\n".join(multi_lines), encoding="utf-8")
    (src_dir / "mod_a.py").write_text("def target_a():\n    return 1\n", encoding="utf-8")
    (src_dir / "mod_b.py").write_text("def target_b():\n    return 2\n", encoding="utf-8")

    db = IndexerDB(str(temp_project / ".vibetrace_reads.db"))
    with db._get_conn() as conn:
        for rel in ("src/multi.py", "src/mod_a.py", "src/mod_b.py"):
            conn.execute(
                "INSERT INTO indexed_files (file_path, content_hash, updated_at) VALUES (?, ?, ?)",
                (rel, "h", 1),
            )
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('ta', 'target_a', 'target_a', 'function', 'src/mod_a.py', 1, 2),
            ('tb', 'target_b', 'target_b', 'function', 'src/mod_b.py', 1, 2);
            """
        )
        for idx in range(4):
            start = idx * 5 + 1
            nid = f"s{idx}"
            conn.execute(
                """
                INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
                VALUES (?, ?, ?, 'function', 'src/multi.py', ?, ?)
                """,
                (nid, f"split_fn_{idx}", f"split_fn_{idx}", start, start + 3),
            )
            conn.execute(
                "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line) "
                "VALUES (?, 'ta', 'calls', ?), (?, 'tb', 'calls', ?)",
                (nid, start + 2, nid, start + 3),
            )

    read_counts: Counter[Path] = Counter()
    orig_read_text = Path.read_text

    def counting_read_text(self: Path, *args, **kwargs) -> str:
        resolved = self.resolve()
        if resolved.is_relative_to(src_dir.resolve()):
            read_counts[resolved] += 1
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting_read_text)

    rep1 = audit_splits(db, temp_project, max_lines=10, margin=5)
    assert rep1.total_splits == 4
    assert any(ov.file_path == "src/multi.py" for ov in rep1.oversized_files)
    assert read_counts[multi_file.resolve()] == 1
    assert all(count == 1 for count in read_counts.values())

    first_split = next(s for s in rep1.splits if s.symbol == "split_fn_0")
    record_split_approval(
        project_root=temp_project,
        symbol=first_split.symbol,
        qualified_name=first_split.qualified_name,
        file_path=first_split.file_path,
        code_hash=first_split.code_hash,
        branches=[b.target_name for b in first_split.branches],
        status="approved",
    )

    # Mutate disk between consecutive audit calls; fresh per-audit cache must detect change
    multi_file.write_text(
        multi_file.read_text(encoding="utf-8").replace("step = 0", "step = 999"),
        encoding="utf-8",
    )
    rep2 = audit_splits(db, temp_project, max_lines=10, margin=5)
    updated_first = next(s for s in rep2.splits if s.symbol == "split_fn_0")
    assert updated_first.status == "MODIFIED_CODE"
    assert updated_first.code_hash != first_split.code_hash


def test_split_audit_ordering_hashes_and_cache_edge_cases(temp_project: Path):
    """Verify ordering by distinct target count, hash parity, and cache/path edge cases."""
    src_dir = temp_project / "src"
    (src_dir / "caller.py").write_text(
        "\n".join(
            [
                "def fn_two():",
                "    t1()",
                "    t2()",
                "def fn_three():",
                "    t1()",
                "    t2()",
                "    t3()",
                "def fn_dup_rel():",
                "    t1()",
                "    t2()",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (src_dir / "t1.py").write_text("def t1(): pass\n", encoding="utf-8")
    (src_dir / "t2.py").write_text("def t2(): pass\n", encoding="utf-8")
    (src_dir / "t3.py").write_text("def t3(): pass\n", encoding="utf-8")

    db = IndexerDB(str(temp_project / ".vibetrace_order.db"))
    with db._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('fn_two', 'fn_two', 'fn_two', 'function', 'src/caller.py', 1, 3),
            ('fn_three', 'fn_three', 'fn_three', 'function', 'src/caller.py', 4, 7),
            ('fn_dup_rel', 'fn_dup_rel', 'fn_dup_rel', 'function', 'src/caller.py', 8, 10),
            ('fn_same_file', 'fn_same_file', 'fn_same_file', 'function', 'src/caller.py', 1, 3),
            ('fn_test', 'fn_test', 'fn_test', 'function', 'tests/test_caller.py', 1, 3),
            ('t1', 't1', 't1', 'function', 'src/t1.py', 1, 1),
            ('t1_b', 't1_b', 't1_b', 'function', 'src/t1.py', 1, 1),
            ('t2', 't2', 't2', 'function', 'src/t2.py', 1, 1),
            ('t3', 't3', 't3', 'function', 'src/t3.py', 1, 1);
            """
        )
        conn.execute(
            """
            INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line)
            VALUES
            ('fn_two', 't1', 'calls', 2),
            ('fn_two', 't2', 'calls', 3),
            ('fn_three', 't1', 'calls', 5),
            ('fn_three', 't2', 'calls', 6),
            ('fn_three', 't3', 'calls', 7),
            ('fn_dup_rel', 't1', 'calls', 9),
            ('fn_dup_rel', 't1', 'routes', 9),
            ('fn_dup_rel', 't2', 'calls', 10),
            ('fn_same_file', 't1', 'calls', 2),
            ('fn_same_file', 't1_b', 'calls', 3),
            ('fn_test', 't1', 'calls', 2),
            ('fn_test', 't2', 'calls', 3);
            """
        )

    splits = scan_architectural_splits(db, temp_project)
    symbols = [s.symbol for s in splits]
    assert symbols[0] == "fn_three"
    assert set(symbols) == {"fn_three", "fn_two", "fn_dup_rel"}

    # Verify SHA-256 hash matches uncached compute_symbol_code_hash
    for split in splits:
        expected_hash = compute_symbol_code_hash(
            split.file_path, split.start_line, split.end_line, temp_project
        )
        assert split.code_hash == expected_hash

    # Verify edge cases: path traversal, missing file, and invalid line bounds
    empty_hash = hashlib.sha256(b"").hexdigest()
    cache: FileLinesCache = {}
    assert compute_symbol_code_hash("../outside.py", 1, 2, temp_project, cache) == empty_hash
    assert cache["../outside.py"] is None
    assert compute_symbol_code_hash("src/missing.py", 1, 2, temp_project, cache) == empty_hash
    assert cache["src/missing.py"] is None
    assert compute_symbol_code_hash("src/caller.py", 10, 2, temp_project, cache) == empty_hash
    assert compute_symbol_code_hash("src/caller.py", 999, 1000, temp_project, cache) == empty_hash


def _seed_scoped_split_project(temp_project: Path) -> IndexerDB:
    """Seeds changed, modified-baseline, risk-baseline, and untouched monolith files."""
    src_dir = temp_project / "src"
    (src_dir / "target_a.py").write_text("def target_a():\n    return 1\n", encoding="utf-8")
    (src_dir / "target_b.py").write_text("def target_b():\n    return 2\n", encoding="utf-8")
    (src_dir / "changed.py").write_text(
        "def new_split():\n    target_a()\n    target_b()\n",
        encoding="utf-8",
    )
    (src_dir / "modified_baseline.py").write_text(
        "def mod_split():\n    # original\n    target_a()\n    target_b()\n",
        encoding="utf-8",
    )
    (src_dir / "risk_baseline.py").write_text(
        "def risk_split():\n    target_a()\n    target_b()\n",
        encoding="utf-8",
    )
    monolith_body = "def untouched_split():\n    target_a()\n    target_b()\n" + "x = 1\n" * 60
    (src_dir / "untouched_monolith.py").write_text(monolith_body, encoding="utf-8")

    db = IndexerDB(str(temp_project / ".vibetrace_scoped.db"))
    with db._get_conn() as conn:
        for rel in (
            "src/target_a.py",
            "src/target_b.py",
            "src/changed.py",
            "src/modified_baseline.py",
            "src/risk_baseline.py",
            "src/untouched_monolith.py",
        ):
            conn.execute(
                "INSERT INTO indexed_files (file_path, content_hash, updated_at) VALUES (?, ?, ?)",
                (rel, "h", 1),
            )
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('ta', 'target_a', 'target_a', 'function', 'src/target_a.py', 1, 2),
            ('tb', 'target_b', 'target_b', 'function', 'src/target_b.py', 1, 2),
            ('n_changed', 'new_split', 'new_split', 'function', 'src/changed.py', 1, 3),
            ('n_mod', 'mod_split', 'mod_split', 'function', 'src/modified_baseline.py', 1, 4),
            ('n_risk', 'risk_split', 'risk_split', 'function', 'src/risk_baseline.py', 1, 3),
            (
                'n_mono', 'untouched_split', 'untouched_split', 'function',
                'src/untouched_monolith.py', 1, 3
            );
            """
        )
        conn.execute(
            """
            INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line)
            VALUES
            ('n_changed', 'ta', 'calls', 2),
            ('n_changed', 'tb', 'calls', 3),
            ('n_mod', 'ta', 'calls', 3),
            ('n_mod', 'tb', 'calls', 4),
            ('n_risk', 'ta', 'calls', 2),
            ('n_risk', 'tb', 'calls', 3),
            ('n_mono', 'ta', 'calls', 2),
            ('n_mono', 'tb', 'calls', 3);
            """
        )

    mod_orig_hash = compute_symbol_code_hash("src/modified_baseline.py", 1, 4, temp_project)
    risk_hash = compute_symbol_code_hash("src/risk_baseline.py", 1, 3, temp_project)
    save_split_baseline(
        temp_project,
        [
            {
                "symbol": "mod_split",
                "qualified_name": "mod_split",
                "file_path": "src/modified_baseline.py",
                "status": "approved",
                "code_hash": mod_orig_hash,
                "branches_count": 2,
                "branches": ["target_a", "target_b"],
                "rationale": "Previously approved",
            },
            {
                "symbol": "risk_split",
                "qualified_name": "risk_split",
                "file_path": "src/risk_baseline.py",
                "status": "risk",
                "code_hash": risk_hash,
                "branches_count": 2,
                "branches": ["target_a", "target_b"],
                "rationale": "Flagged as risk",
            },
            {
                "symbol": "<file>",
                "qualified_name": "<file>",
                "file_path": "src/untouched_monolith.py",
                "status": "approved",
                "code_hash": "",
                "branches_count": 0,
                "branches": [],
                "rationale": "File-level approval should not affect architectural split scope",
            },
        ],
    )
    # Modify modified_baseline.py on disk so it triggers MODIFIED_CODE
    (src_dir / "modified_baseline.py").write_text(
        "def mod_split():\n    # edited after baseline\n    target_a()\n    target_b()\n",
        encoding="utf-8",
    )
    return db


def test_scoped_audit_splits_reads_only_targets_skips_oversized_and_detects_baseline_statuses(
    temp_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """Scoped audit_splits reads only target files, skips oversized scans, detects drift/risk."""
    db = _seed_scoped_split_project(temp_project)
    src_dir = temp_project / "src"

    read_counts: Counter[Path] = Counter()
    orig_read_text = Path.read_text

    def counting_read_text(self: Path, *args, **kwargs) -> str:
        resolved = self.resolve()
        if resolved.is_relative_to(src_dir.resolve()):
            read_counts[resolved] += 1
        return orig_read_text(self, *args, **kwargs)

    def fail_if_oversized_called(*args, **kwargs):
        raise AssertionError(
            "scan_oversized_files should not be called when include_oversized=False"
        )

    monkeypatch.setattr(Path, "read_text", counting_read_text)
    monkeypatch.setattr(
        "vibetrace.services.split_audit_service.scan_oversized_files",
        fail_if_oversized_called,
    )

    rep = audit_splits(
        db,
        temp_project,
        max_lines=20,
        margin=5,
        file_list=[
            r"src\changed.py",
            "/src/modified_baseline.py",
            "src/risk_baseline.py",
        ],
        include_oversized=False,
    )

    assert rep.oversized_files == []
    statuses = {s.symbol: s.status for s in rep.splits}
    assert statuses == {
        "new_split": "NEW_UNAPPROVED",
        "mod_split": "MODIFIED_CODE",
        "risk_split": "RISK",
    }
    assert set(read_counts.keys()) == {
        (src_dir / "changed.py").resolve(),
        (src_dir / "modified_baseline.py").resolve(),
        (src_dir / "risk_baseline.py").resolve(),
    }
    assert (src_dir / "untouched_monolith.py").resolve() not in read_counts
    assert all(count == 1 for count in read_counts.values())


def test_scan_architectural_splits_chunks_large_file_list(temp_project: Path):
    """Ensure file_list exceeding SQLite chunk size executes chunked IN queries cleanly."""
    db = _seed_scoped_split_project(temp_project)

    select_queries: list[str] = []
    orig_get_conn = db._get_conn

    @contextmanager
    def traced_get_conn():
        with orig_get_conn() as conn:
            conn.set_trace_callback(
                lambda sql: select_queries.append(sql)
                if sql.lstrip().upper().startswith("SELECT")
                else None
            )
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    db._get_conn = traced_get_conn  # type: ignore[method-assign]

    large_file_list = [f"src/nonexistent_{idx:04d}.py" for idx in range(550)]
    large_file_list.extend(["src/changed.py", "src/risk_baseline.py", "src/changed.py"])

    splits = scan_architectural_splits(db, temp_project, file_list=large_file_list)
    assert {s.symbol for s in splits} == {"new_split", "risk_split"}
    assert len(select_queries) == 2


def test_unified_review_scopes_split_audit_and_handles_missing_baseline_paths(
    temp_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """run_unified_review scopes changed-file split audits, skips oversized, and falls back."""
    from vibetrace.services import review_service
    from vibetrace.services.split_audit_service import audit_splits as real_audit_splits

    db = _seed_scoped_split_project(temp_project)
    src_dir = temp_project / "src"

    calls: list[dict[str, object]] = []

    def spy_audit_splits(*args, **kwargs):
        calls.append(dict(kwargs))
        return real_audit_splits(*args, **kwargs)

    read_counts: Counter[Path] = Counter()
    orig_read_text = Path.read_text

    def counting_read_text(self: Path, *args, **kwargs) -> str:
        resolved = self.resolve()
        if resolved.is_relative_to(src_dir.resolve()):
            read_counts[resolved] += 1
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(review_service, "audit_splits", spy_audit_splits)
    monkeypatch.setattr(
        review_service,
        "_detect_git_changed_files",
        lambda _root: ({"src/changed.py"}, ""),
    )
    monkeypatch.setattr(Path, "read_text", counting_read_text)

    # 1. Changed-file review scopes to changed + non-file baseline paths and disables oversized scan
    rep_changed = review_service.run_unified_review(db, temp_project, scope="changed")
    assert len(calls) == 1
    assert calls[0]["include_oversized"] is False
    assert calls[0]["file_list"] == [
        "src/changed.py",
        "src/modified_baseline.py",
        "src/risk_baseline.py",
    ]
    assert {s.symbol: s.status for s in rep_changed.actionable_splits} == {
        "new_split": "NEW_UNAPPROVED",
        "mod_split": "MODIFIED_CODE",
        "risk_split": "RISK",
    }
    assert rep_changed.new_splits_count == 1
    assert rep_changed.modified_splits_count == 2
    assert rep_changed.passed is False
    assert (src_dir / "untouched_monolith.py").resolve() not in read_counts

    # 2. Full-scope review keeps file_list=None and still disables oversized scan
    calls.clear()
    rep_full = review_service.run_unified_review(db, temp_project, scope="full")
    assert len(calls) == 1
    assert calls[0]["file_list"] is None
    assert calls[0]["include_oversized"] is False
    assert {s.symbol for s in rep_full.actionable_splits} == {
        "new_split",
        "mod_split",
        "risk_split",
        "untouched_split",
    }

    # 3. Non-file baseline record omitting file_path triggers unscoped fallback
    save_split_baseline(
        temp_project,
        [
            {
                "symbol": "risk_split",
                "qualified_name": "risk_split",
                "file_path": "",
                "status": "risk",
                "code_hash": compute_symbol_code_hash("src/risk_baseline.py", 1, 3, temp_project),
                "branches_count": 2,
                "branches": ["target_a", "target_b"],
                "rationale": "Legacy baseline entry without file_path",
            }
        ],
    )
    calls.clear()
    rep_fallback = review_service.run_unified_review(db, temp_project, scope="changed")
    assert len(calls) == 1
    assert calls[0]["file_list"] is None
    assert calls[0]["include_oversized"] is False
    assert {s.symbol: s.status for s in rep_fallback.actionable_splits} == {
        "new_split": "NEW_UNAPPROVED",
        "risk_split": "RISK",
    }

def test_split_audit_symbol_filter_pushes_down_to_sql_and_hashes_only_matches(
    temp_project: Path, monkeypatch: pytest.MonkeyPatch
):
    """Ensure single-symbol split audits filter in SQL and hash only matching symbol files."""
    src_dir = temp_project / "src"
    alpha_file = src_dir / "alpha.py"
    beta_file = src_dir / "beta.py"
    gamma_file = src_dir / "gamma.py"
    alpha_file.write_text("def alpha_dispatch():\n    t1()\n    t2()\n", encoding="utf-8")
    beta_file.write_text("def beta_dispatch():\n    t1()\n    t2()\n", encoding="utf-8")
    gamma_file.write_text("def gamma_dispatch():\n    t1()\n    t2()\n", encoding="utf-8")
    (src_dir / "t1.py").write_text("def t1(): pass\n", encoding="utf-8")
    (src_dir / "t2.py").write_text("def t2(): pass\n", encoding="utf-8")

    db = IndexerDB(str(temp_project / ".vibetrace_symbol_filter.db"))
    with db._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line)
            VALUES
            ('n_alpha', 'alpha_dispatch', 'alpha.alpha_dispatch', 'function', 'src/alpha.py', 1, 3),
            ('n_beta', 'beta_dispatch', 'beta.beta_dispatch', 'function', 'src/beta.py', 1, 3),
            ('n_gamma', 'gamma_dispatch', 'gamma.gamma_dispatch', 'function', 'src/gamma.py', 1, 3),
            ('n_t1', 't1', 't1', 'function', 'src/t1.py', 1, 1),
            ('n_t2', 't2', 't2', 'function', 'src/t2.py', 1, 1);
            """
        )
        conn.execute(
            """
            INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line)
            VALUES
            ('n_alpha', 'n_t1', 'calls', 2),
            ('n_alpha', 'n_t2', 'calls', 3),
            ('n_beta', 'n_t1', 'calls', 2),
            ('n_beta', 'n_t2', 'calls', 3),
            ('n_gamma', 'n_t1', 'calls', 2),
            ('n_gamma', 'n_t2', 'calls', 3);
            """
        )

    full_report = audit_splits(db, temp_project)
    assert full_report.total_splits == 3
    expected_alpha = next(s for s in full_report.splits if s.symbol == "alpha_dispatch")
    expected_beta = next(s for s in full_report.splits if s.symbol == "beta_dispatch")

    read_counts: Counter[Path] = Counter()
    orig_read_text = Path.read_text

    def counting_read_text(self: Path, *args, **kwargs) -> str:
        resolved = self.resolve()
        if resolved.is_relative_to(src_dir.resolve()):
            read_counts[resolved] += 1
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting_read_text)

    # Filter by short symbol name -> reads/hashes only src/alpha.py
    alpha_report = audit_splits(db, temp_project, symbol="alpha_dispatch")
    assert alpha_report.total_splits == 1
    assert alpha_report.splits[0] == expected_alpha
    assert read_counts[alpha_file.resolve()] == 1
    assert read_counts[beta_file.resolve()] == 0
    assert read_counts[gamma_file.resolve()] == 0

    # Filter by qualified name -> reads/hashes only src/beta.py
    read_counts.clear()
    beta_report = audit_splits(db, temp_project, symbol="beta.beta_dispatch")
    assert beta_report.total_splits == 1
    assert beta_report.splits[0] == expected_beta
    assert read_counts[beta_file.resolve()] == 1
    assert read_counts[alpha_file.resolve()] == 0
    assert read_counts[gamma_file.resolve()] == 0

    # HTTP GET /api/splits/audit?symbol=alpha_dispatch matches and reads only src/alpha.py
    read_counts.clear()
    monkeypatch.setattr("vibetrace.server_api.db", db)
    monkeypatch.setattr("vibetrace.server_api.project_root", temp_project)
    client = TestClient(app)
    res = client.get("/api/splits/audit", params={"symbol": "alpha_dispatch"})
    assert res.status_code == 200
    payload = res.json()
    assert payload["total_splits"] == 1
    assert payload["splits"][0]["symbol"] == "alpha_dispatch"
    assert payload["splits"][0]["code_hash"] == expected_alpha.code_hash
    assert read_counts[alpha_file.resolve()] == 1
    assert read_counts[beta_file.resolve()] == 0
    assert read_counts[gamma_file.resolve()] == 0
