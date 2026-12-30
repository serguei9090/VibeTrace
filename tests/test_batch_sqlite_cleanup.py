"""Regression tests for batched SQLite cleanup, thresholded FTS5 rebuilds, and git-delta sync."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

import pytest

from vibetrace.indexer import db as db_mod
from vibetrace.indexer.db import Edge, IndexerDB, Node
from vibetrace.indexer.main import reindex_all

_EXPECTED_TRIGGERS = {
    "nodes_ai",
    "nodes_ad",
    "nodes_au",
    "nodes_trigram_ai",
    "nodes_trigram_ad",
    "nodes_trigram_au",
}


def _get_node_triggers(db: IndexerDB) -> set[str]:
    with db._get_conn() as conn:
        return {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'nodes'"
            ).fetchall()
        }


def _assert_fts_integrity(db: IndexerDB) -> None:
    with db._get_conn() as conn:
        conn.execute("INSERT INTO nodes_fts(nodes_fts) VALUES('integrity-check')")
        conn.execute("INSERT INTO nodes_ast_trigram(nodes_ast_trigram) VALUES('integrity-check')")


def _make_node(node_id: str, name: str, file_path: str) -> Node:
    return Node(
        id=node_id,
        name=name,
        qualified_name=name,
        kind="function",
        file_path=file_path,
        start_line=1,
        end_line=5,
        signature="() -> None",
        docstring=f"Docstring for {name}",
    )


def test_thresholded_fts5_trigger_suspension_and_restoration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Suspend FTS5 and trigram triggers on cold DB or >= threshold; keep active below threshold."""
    db = IndexerDB(str(tmp_path / "threshold.db"))
    suspend_calls = 0
    restore_calls = 0

    real_suspend = db_mod._suspend_nodes_fts_triggers
    real_restore = db_mod._restore_nodes_fts_triggers

    def spy_suspend(conn: sqlite3.Connection) -> None:
        nonlocal suspend_calls
        suspend_calls += 1
        real_suspend(conn)
        active = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'nodes'"
            ).fetchall()
        }
        assert _EXPECTED_TRIGGERS.isdisjoint(active)

    def spy_restore(conn: sqlite3.Connection) -> None:
        nonlocal restore_calls
        restore_calls += 1
        real_restore(conn)
        active = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'nodes'"
            ).fetchall()
        }
        assert _EXPECTED_TRIGGERS.issubset(active)

    monkeypatch.setattr(db_mod, "_suspend_nodes_fts_triggers", spy_suspend)
    monkeypatch.setattr(db_mod, "_restore_nodes_fts_triggers", spy_restore)

    # 1. Cold DB (nodes table empty) suspends triggers even for a small batch
    db.batch_save_workspace_index(
        [
            (
                "src/a.py",
                "h1",
                [_make_node("src/a.py::alpha_fn1", "alpha_fn1", "src/a.py")],
                [],
                None,
                None,
            )
        ],
        fts_rebuild_threshold=10,
    )
    assert suspend_calls == 1
    assert restore_calls == 1
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("alpha_fn1")] == ["src/a.py::alpha_fn1"]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("pha_fn1")] == ["src/a.py::alpha_fn1"]

    # 2. Non-empty DB with batch below threshold keeps triggers active
    db.batch_save_workspace_index(
        [
            (
                "src/b.py",
                "h2",
                [_make_node("src/b.py::beta_fn2", "beta_fn2", "src/b.py")],
                [],
                None,
                None,
            )
        ],
        fts_rebuild_threshold=10,
    )
    assert suspend_calls == 1
    assert restore_calls == 1
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("beta_fn2")] == ["src/b.py::beta_fn2"]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("eta_fn2")] == ["src/b.py::beta_fn2"]

    # 3. Non-empty DB with batch >= threshold suspends and restores triggers
    bulk_nodes = [
        _make_node(f"src/c.py::gamma_fn_{i}", f"gamma_fn_{i}", "src/c.py") for i in range(10)
    ]
    db.batch_save_workspace_index(
        [("src/c.py", "h3", bulk_nodes, [], None, None)],
        fts_rebuild_threshold=10,
    )
    assert suspend_calls == 2
    assert restore_calls == 2
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("gamma_fn_9")] == ["src/c.py::gamma_fn_9"]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("mma_fn_9")] == ["src/c.py::gamma_fn_9"]
    db.close()


def test_trigger_restoration_on_mid_transaction_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mid-transaction failure after DROP TRIGGER rolls back both data and trigger drops."""
    db = IndexerDB(str(tmp_path / "rollback_triggers.db"))
    db.upsert_node(_make_node("src/keep.py::existing", "existing", "src/keep.py"))
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))

    # Fail inside _restore_nodes_fts_triggers AFTER triggers were dropped and nodes written
    def boom(_conn: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("simulated mid-transaction failure")

    monkeypatch.setattr(db_mod, "_restore_nodes_fts_triggers", boom)

    nodes = [
        _make_node(f"src/new.py::rollback_n_{i}", f"rollback_n_{i}", "src/new.py") for i in range(5)
    ]
    with pytest.raises(sqlite3.OperationalError, match="simulated mid-transaction failure"):
        db.batch_save_workspace_index(
            [("src/new.py", "h_fail", nodes, [], None, None)],
            fts_rebuild_threshold=3,
        )

    # Rollback must have restored all FTS5 and trigram triggers and preserved prior DB state
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    assert db.get_node("src/keep.py::existing") is not None
    assert db.get_node("src/new.py::rollback_n_0") is None
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("existing")] == ["src/keep.py::existing"]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("isting")] == ["src/keep.py::existing"]
    assert db.search_lexical("rollback_n_0") == []
    assert db.search_ast_exact_or_prefix("back_n_0") == []
    db.close()


def test_trigram_integrity_across_full_reindex_and_incremental_deltas(tmp_path: Path) -> None:
    """Cold load, full re-index, and incremental deltas keep nodes_ast_trigram accurate."""
    db = IndexerDB(str(tmp_path / "trigram_lifecycle.db"))

    # 1. Cold load (triggers suspended & rebuilt)
    initial_files = [
        (
            f"src/mod_{f}.py",
            f"h_v1_{f}",
            [
                _make_node(
                    f"src/mod_{f}.py::svc_v1_{f}_{i}",
                    f"svc_v1_{f}_{i}",
                    f"src/mod_{f}.py",
                )
                for i in range(4)
            ],
            [],
            None,
            None,
        )
        for f in range(3)
    ]
    db.batch_save_workspace_index(initial_files, fts_rebuild_threshold=10)
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_ast_exact_or_prefix("v1_2_3")] == [
        "src/mod_2.py::svc_v1_2_3"
    ]

    # 2. Full re-index above threshold (replaces all files; triggers suspended & rebuilt)
    reindexed_files = [
        (
            f"src/mod_{f}.py",
            f"h_v2_{f}",
            [
                _make_node(
                    f"src/mod_{f}.py::svc_v2_{f}_{i}",
                    f"svc_v2_{f}_{i}",
                    f"src/mod_{f}.py",
                )
                for i in range(4)
            ],
            [],
            None,
            None,
        )
        for f in range(3)
    ]
    db.batch_save_workspace_index(reindexed_files, fts_rebuild_threshold=10)
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert db.search_ast_exact_or_prefix("v1_2_3") == []
    assert [r["id"] for r in db.search_ast_exact_or_prefix("v2_2_3")] == [
        "src/mod_2.py::svc_v2_2_3"
    ]

    # 3. Incremental delta below threshold (update mod_0, delete mod_1; triggers stay active)
    db.batch_save_workspace_index(
        [
            (
                "src/mod_0.py",
                "h_v3_0",
                [_make_node("src/mod_0.py::svc_v3_0_0", "svc_v3_0_0", "src/mod_0.py")],
                [],
                None,
                None,
            )
        ],
        deleted_files=["src/mod_1.py"],
        fts_rebuild_threshold=10,
    )
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert db.search_ast_exact_or_prefix("v2_0_0") == []
    assert db.search_ast_exact_or_prefix("v2_1_0") == []
    assert [r["id"] for r in db.search_ast_exact_or_prefix("v3_0_0")] == [
        "src/mod_0.py::svc_v3_0_0"
    ]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("v2_2_3")] == [
        "src/mod_2.py::svc_v2_2_3"
    ]

    # 4. Incremental delta above threshold (update mod_2 with 10 nodes; triggers suspended)
    db.batch_save_workspace_index(
        [
            (
                "src/mod_2.py",
                "h_v4_2",
                [
                    _make_node(
                        f"src/mod_2.py::svc_v4_2_{i}",
                        f"svc_v4_2_{i}",
                        "src/mod_2.py",
                    )
                    for i in range(10)
                ],
                [],
                None,
                None,
            )
        ],
        fts_rebuild_threshold=10,
    )
    assert _EXPECTED_TRIGGERS.issubset(_get_node_triggers(db))
    _assert_fts_integrity(db)
    assert db.search_ast_exact_or_prefix("v2_2_3") == []
    assert [r["id"] for r in db.search_ast_exact_or_prefix("v4_2_9")] == [
        "src/mod_2.py::svc_v4_2_9"
    ]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("v3_0_0")] == [
        "src/mod_0.py::svc_v3_0_0"
    ]
    db.close()


def test_explain_query_plan_no_full_table_scans(tmp_path: Path) -> None:
    """EXPLAIN QUERY PLAN for edge_targets pruning and taint contract deletes uses indexes."""
    db = IndexerDB(str(tmp_path / "eqp_cleanup.db"))
    with db._get_conn() as conn:
        prune_plan = " | ".join(
            row["detail"]
            for row in conn.execute(
                """
                EXPLAIN QUERY PLAN
                DELETE FROM edge_targets
                WHERE target_id IN (?, ?)
                  AND NOT EXISTS (
                      SELECT 1 FROM edges WHERE edges.to_node_id = edge_targets.target_id
                  )
                """,
                ("t1", "t2"),
            ).fetchall()
        )
        assert "SCAN edge_targets" not in prune_plan
        assert "SCAN edges" not in prune_plan
        assert "idx_edges_to" in prune_plan

        range_plan = " | ".join(
            row["detail"]
            for row in conn.execute(
                """
                EXPLAIN QUERY PLAN
                DELETE FROM function_taint_contracts
                WHERE symbol_id >= ? AND symbol_id < ?
                """,
                ("src/app.py:", "src/app.py;"),
            ).fetchall()
        )
        assert "SCAN function_taint_contracts" not in range_plan
        assert "SEARCH function_taint_contracts" in range_plan
        assert "idx_ftc_symbol_id" in range_plan

        exact_plan = " | ".join(
            row["detail"]
            for row in conn.execute(
                """
                EXPLAIN QUERY PLAN
                DELETE FROM function_taint_contracts
                WHERE symbol_id IN (?, ?)
                """,
                ("src/app.py::foo", "src/app.py::bar"),
            ).fetchall()
        )
        assert "SCAN function_taint_contracts" not in exact_plan
        assert "SEARCH function_taint_contracts" in exact_plan
    db.close()


def test_candidate_scoped_edge_targets_and_taint_contract_cleanup(tmp_path: Path) -> None:
    """Candidate-scoped pruning preserves live edge_targets and sibling taint contracts."""
    db = IndexerDB(str(tmp_path / "scoped_cleanup.db"))

    n_a = _make_node("src/app.py::a", "a", "src/app.py")
    n_b = _make_node("src/other.py::b", "b", "src/other.py")
    n_sib = _make_node("src/app.py2::s", "s", "src/app.py2")

    # Both files reference shared_target; src/app.py also references only_a_target
    db.batch_save_workspace_index(
        [
            (
                "src/app.py",
                "h_a1",
                [n_a],
                [
                    Edge(
                        from_node_id="src/app.py::a",
                        to_node_id="unresolved:shared",
                        relation_type="calls",
                        call_line=2,
                    ),
                    Edge(
                        from_node_id="src/app.py::a",
                        to_node_id="unresolved:only_a",
                        relation_type="calls",
                        call_line=3,
                    ),
                ],
                None,
                {
                    "unresolved:shared": ("src/lib.py", "shared"),
                    "unresolved:only_a": ("src/lib.py", "only_a"),
                },
            ),
            (
                "src/other.py",
                "h_b1",
                [n_b],
                [
                    Edge(
                        from_node_id="src/other.py::b",
                        to_node_id="unresolved:shared",
                        relation_type="calls",
                        call_line=2,
                    )
                ],
                None,
                {"unresolved:shared": ("src/lib.py", "shared")},
            ),
            ("src/app.py2", "h_s1", [n_sib], [], None, None),
        ]
    )

    with db._get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO function_taint_contracts (symbol_id, contract_json, file_hash, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("src/app.py::a", "{}", "h_a1", 1),
                ("src/app.py::orphan_fn", "{}", "h_a1", 1),
                ("src/app.py2::s", "{}", "h_s1", 1),
            ],
        )
        conn.commit()

    # Re-save src/app.py dropping only_a edge
    db.batch_save_file_index(
        "src/app.py",
        "h_a2",
        [n_a],
        [
            Edge(
                from_node_id="src/app.py::a",
                to_node_id="unresolved:shared",
                relation_type="calls",
                call_line=2,
            )
        ],
        target_symbols={"unresolved:shared": ("src/lib.py", "shared")},
    )

    with db._get_conn() as conn:
        targets = {r[0] for r in conn.execute("SELECT target_id FROM edge_targets").fetchall()}
        assert targets == {"unresolved:shared"}
        contracts = {
            r[0] for r in conn.execute("SELECT symbol_id FROM function_taint_contracts").fetchall()
        }
        # src/app.py contracts deleted, sibling src/app.py2 contract untouched
        assert contracts == {"src/app.py2::s"}

    # clear_file on src/app.py preserves unresolved:shared (still referenced by src/other.py)
    db.clear_file("src/app.py")
    with db._get_conn() as conn:
        targets = {r[0] for r in conn.execute("SELECT target_id FROM edge_targets").fetchall()}
        assert targets == {"unresolved:shared"}

    # clear_file on src/other.py removes the last reference so unresolved:shared is pruned
    db.clear_file("src/other.py")
    with db._get_conn() as conn:
        targets = {r[0] for r in conn.execute("SELECT target_id FROM edge_targets").fetchall()}
        assert targets == set()

    _assert_fts_integrity(db)
    db.close()


def test_git_delta_sync_uses_single_workspace_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multi-file git-delta sync persists via one batch_save_workspace_index call."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True)

    (repo_dir / "a.py").write_text("def a_v1():\n    return 1\n", encoding="utf-8")
    (repo_dir / "b.py").write_text("def b_v1():\n    return 2\n", encoding="utf-8")
    (repo_dir / "c.py").write_text("def c_v1():\n    return 3\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo_dir, check=True)

    db = IndexerDB(str(tmp_path / "delta_batch.db"))
    reindex_all(db, str(repo_dir), verbose=False, project_root=repo_dir, use_lsp=False)

    # Modify a.py, add d.py, delete b.py
    (repo_dir / "a.py").write_text("def a_v2():\n    return 10\n", encoding="utf-8")
    (repo_dir / "d.py").write_text("def d_v1():\n    return 4\n", encoding="utf-8")
    (repo_dir / "b.py").unlink()
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-qm", "multi-file delta"], cwd=repo_dir, check=True)

    batch_calls = 0
    file_save_calls = 0
    clear_calls = 0

    real_batch = db.batch_save_workspace_index
    real_file_save = db.batch_save_file_index
    real_clear = db.clear_file

    def spy_batch(*args, **kwargs):
        nonlocal batch_calls
        batch_calls += 1
        return real_batch(*args, **kwargs)

    def spy_file_save(*args, **kwargs):
        nonlocal file_save_calls
        file_save_calls += 1
        return real_file_save(*args, **kwargs)

    def spy_clear(*args, **kwargs):
        nonlocal clear_calls
        clear_calls += 1
        return real_clear(*args, **kwargs)

    monkeypatch.setattr(db, "batch_save_workspace_index", spy_batch)
    monkeypatch.setattr(db, "batch_save_file_index", spy_file_save)
    monkeypatch.setattr(db, "clear_file", spy_clear)

    reindex_all(db, str(repo_dir), verbose=False, project_root=repo_dir, use_lsp=False)

    assert batch_calls == 1
    assert file_save_calls == 0
    assert clear_calls == 0
    assert len(db.find_nodes_by_name("a_v2")) == 1
    assert len(db.find_nodes_by_name("d_v1")) == 1
    assert len(db.find_nodes_by_name("b_v1")) == 0
    _assert_fts_integrity(db)
    db.close()


def test_git_delta_partial_parse_failure_persists_valid_batch_and_preserves_sha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Partial parse failure persists valid delta + taint cleanup in one batch and keeps SHA."""
    from vibetrace.indexer.git_utils import get_git_sha
    from vibetrace.indexer.parsers import ParserFactory

    repo_dir = tmp_path / "repo_partial"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True)

    (repo_dir / "a.py").write_text("def a_v1():\n    return 1\n", encoding="utf-8")
    (repo_dir / "b.py").write_text("def b_v1():\n    return 2\n", encoding="utf-8")
    (repo_dir / "ignored.py").write_text("def ign_v1():\n    return 3\n", encoding="utf-8")
    (repo_dir / "bad.py").write_text("def bad_v1():\n    return 4\n", encoding="utf-8")
    (repo_dir / "keep.py").write_text("def keep_v1():\n    return 5\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo_dir, check=True)

    db = IndexerDB(str(tmp_path / "partial_delta.db"))
    reindex_all(db, str(repo_dir), verbose=False, project_root=repo_dir, use_lsp=False)
    initial_sha = db.get_meta("last_indexed_git_sha")
    assert initial_sha == get_git_sha(repo_dir)

    # Seed taint contracts including a sibling prefix ("a.py2::sib") that must not be touched
    with db._get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO function_taint_contracts (symbol_id, contract_json, file_hash, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("a.py::a_v1", "{}", "h1", 1),
                ("b.py::b_v1", "{}", "h2", 1),
                ("ignored.py::ign_v1", "{}", "h3", 1),
                ("keep.py::keep_v1", "{}", "h4", 1),
                ("a.py2::sib", "{}", "h5", 1),
            ],
        )
        conn.commit()

    # Multi-file delta: modify a.py, add d.py, delete b.py, ignore+modify ignored.py, modify bad.py
    (repo_dir / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (repo_dir / "a.py").write_text("def a_v2():\n    return 10\n", encoding="utf-8")
    (repo_dir / "d.py").write_text("def d_v1():\n    return 20\n", encoding="utf-8")
    (repo_dir / "b.py").unlink()
    (repo_dir / "ignored.py").write_text("def ign_v2():\n    return 30\n", encoding="utf-8")
    (repo_dir / "bad.py").write_text("def bad_v2():\n    return 40\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-qm", "partial fail delta"], cwd=repo_dir, check=True)
    second_sha = get_git_sha(repo_dir)
    assert second_sha != initial_sha

    should_fail = True
    real_get_parser = ParserFactory.get_parser

    class _FailingParser:
        def __init__(self) -> None:
            self.last_imported_symbols: dict[str, tuple[str, str]] = {}
            self.last_target_symbols: dict[str, tuple[str, str]] = {}

        def extract(self, _rel_path: str, _source: bytes):
            raise RuntimeError("simulated parse failure")

    def fake_get_parser(rel_path: str, resolver=None):
        if should_fail and rel_path == "bad.py":
            return _FailingParser()
        return real_get_parser(rel_path, resolver=resolver)

    batch_calls = 0
    file_save_calls = 0
    clear_calls = 0
    real_batch = db.batch_save_workspace_index
    real_file_save = db.batch_save_file_index
    real_clear = db.clear_file

    def spy_batch(*args, **kwargs):
        nonlocal batch_calls
        batch_calls += 1
        return real_batch(*args, **kwargs)

    def spy_file_save(*args, **kwargs):
        nonlocal file_save_calls
        file_save_calls += 1
        return real_file_save(*args, **kwargs)

    def spy_clear(*args, **kwargs):
        nonlocal clear_calls
        clear_calls += 1
        return real_clear(*args, **kwargs)

    monkeypatch.setattr(ParserFactory, "get_parser", staticmethod(fake_get_parser))
    monkeypatch.setattr(db, "batch_save_workspace_index", spy_batch)
    monkeypatch.setattr(db, "batch_save_file_index", spy_file_save)
    monkeypatch.setattr(db, "clear_file", spy_clear)

    stats = reindex_all(db, str(repo_dir), verbose=False, project_root=repo_dir, use_lsp=False)

    assert batch_calls == 1
    assert file_save_calls == 0
    assert clear_calls == 0
    assert stats["files_processed"] == 2
    assert set(stats["modified_files"]) == {"a.py", "d.py"}
    # Valid edits and deletions persisted despite bad.py failing
    assert len(db.find_nodes_by_name("a_v2")) == 1
    assert len(db.find_nodes_by_name("d_v1")) == 1
    assert len(db.find_nodes_by_name("b_v1")) == 0
    assert len(db.find_nodes_by_name("ign_v1")) == 0
    # Stale taint contracts purged for modified, deleted, and newly ignored files; others preserved
    with db._get_conn() as conn:
        remaining_contracts = {
            r[0] for r in conn.execute("SELECT symbol_id FROM function_taint_contracts").fetchall()
        }
    assert remaining_contracts == {"keep.py::keep_v1", "a.py2::sib"}
    # Sync SHA must NOT advance when any file failed to parse
    assert db.get_meta("last_indexed_git_sha") == initial_sha

    # Retry once bad.py parses cleanly: bad.py is indexed and SHA advances
    should_fail = False
    retry_stats = reindex_all(
        db, str(repo_dir), verbose=False, project_root=repo_dir, use_lsp=False
    )
    assert batch_calls == 2
    assert retry_stats["files_processed"] == 1
    assert retry_stats["modified_files"] == ["bad.py"]
    assert len(db.find_nodes_by_name("bad_v2")) == 1
    assert db.get_meta("last_indexed_git_sha") == second_sha
    _assert_fts_integrity(db)
    db.close()
