"""Tests for external-content FTS5 (nodes_fts) with rowid triggers and migration."""

from __future__ import annotations

import concurrent.futures
import re
import sqlite3
from pathlib import Path

from vibetrace.indexer.db import Edge, IndexerDB, Node


def _assert_fts_integrity(db: IndexerDB) -> None:
    """Run SQLite FTS5 integrity-check against the external-content nodes table."""
    with db._get_conn() as conn:
        conn.execute("INSERT INTO nodes_fts(nodes_fts) VALUES('integrity-check')")


def _make_node(
    node_id: str,
    name: str,
    file_path: str,
    *,
    qualified_name: str | None = None,
    signature: str | None = "(x: int) -> None",
    docstring: str | None = "Sample symbol docstring.",
    start_line: int = 1,
    end_line: int = 10,
) -> Node:
    return Node(
        id=node_id,
        name=name,
        qualified_name=qualified_name or name,
        kind="function",
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
        signature=signature,
        docstring=docstring,
    )


def test_fts5_integrity_across_all_write_paths(tmp_path: Path) -> None:
    """FTS5 integrity-check passes after upsert, file save, clear, batch save, and centrality."""
    db = IndexerDB(str(tmp_path / "integrity.db"))

    # 1. Single-node insert and conflict update (including NULL signature/docstring)
    n1 = _make_node("a::alpha", "alpha", "src/a.py", signature=None, docstring=None)
    db.upsert_node(n1)
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("alpha")] == ["a::alpha"]

    n1_updated = _make_node(
        "a::alpha",
        "alpha_renamed",
        "src/a.py",
        qualified_name="ModuleA.alpha_renamed",
        signature="(payload: bytes) -> bool",
        docstring="Validates signed webhook payloads.",
    )
    db.upsert_node(n1_updated)
    _assert_fts_integrity(db)
    assert db.search_lexical("alpha_renamed")[0]["id"] == "a::alpha"
    assert db.search_lexical("webhook")[0]["id"] == "a::alpha"

    # 2. batch_save_file_index (insert, update, and symbol deletion)
    b1 = _make_node("b::beta", "beta_handler", "src/b.py", docstring="Handles beta requests.")
    b2 = _make_node("b::gamma", "gamma_helper", "src/b.py", docstring="Gamma helper utility.")
    db.batch_save_file_index(
        "src/b.py",
        "hash_b_1",
        [b1, b2],
        [Edge(from_node_id="b::beta", to_node_id="b::gamma", relation_type="calls", call_line=5)],
    )
    _assert_fts_integrity(db)
    assert {r["id"] for r in db.search_lexical("beta_handler")} == {"b::beta"}
    assert {r["id"] for r in db.search_lexical("gamma_helper")} == {"b::gamma"}

    # Update src/b.py removing gamma_helper and renaming beta_handler
    b1_v2 = _make_node("b::beta", "beta_v2", "src/b.py", docstring="Refactored beta processor.")
    db.batch_save_file_index("src/b.py", "hash_b_2", [b1_v2], [])
    _assert_fts_integrity(db)
    assert db.search_lexical("gamma_helper") == []
    assert [r["id"] for r in db.search_lexical("beta_v2")] == ["b::beta"]

    # 3. clear_file
    db.clear_file("src/b.py")
    _assert_fts_integrity(db)
    assert db.search_lexical("beta_v2") == []

    # 4. batch_save_workspace_index (dirty files + deleted files)
    c1 = _make_node("c::delta", "delta_sync", "src/c.py", docstring="Delta sync worker.")
    d1 = _make_node("d::epsilon", "epsilon_job", "src/d.py", docstring="Epsilon batch job.")
    db.batch_save_workspace_index(
        [
            ("src/c.py", "hash_c_1", [c1], [], None, None),
            (
                "src/d.py",
                "hash_d_1",
                [d1],
                [
                    Edge(
                        from_node_id="d::epsilon",
                        to_node_id="c::delta",
                        relation_type="calls",
                        call_line=4,
                    )
                ],
                None,
                None,
            ),
        ]
    )
    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("delta_sync")] == ["c::delta"]
    assert [r["id"] for r in db.search_lexical("epsilon_job")] == ["d::epsilon"]

    # Update src/c.py and delete src/a.py in a single workspace batch
    c1_v2 = _make_node("c::delta", "delta_sync_v2", "src/c.py", docstring="Updated delta worker.")
    db.batch_save_workspace_index(
        [("src/c.py", "hash_c_2", [c1_v2], [], None, None)],
        deleted_files=["src/a.py"],
    )
    _assert_fts_integrity(db)
    assert db.search_lexical("alpha_renamed") == []
    assert [r["id"] for r in db.search_lexical("delta_sync_v2")] == ["c::delta"]

    # 5. Centrality updates (both in-degree and PageRank)
    db.update_centrality_scores(use_pagerank=False)
    _assert_fts_integrity(db)
    db.update_centrality_scores(use_pagerank=True)
    _assert_fts_integrity(db)


def test_centrality_update_does_not_trigger_fts5_writes(tmp_path: Path) -> None:
    """Column-scoped nodes_au trigger must not fire on centrality-only updates."""
    db = IndexerDB(str(tmp_path / "centrality_trigger.db"))
    n1 = _make_node("f::one", "compute_one", "src/f.py")
    n2 = _make_node("f::two", "compute_two", "src/f.py")
    db.upsert_node(n1)
    db.upsert_node(n2)

    with db._get_conn() as conn:
        # Updating only centrality should touch strictly the 1 row in nodes (no FTS5 trigger writes)
        before_centrality = conn.total_changes
        conn.execute("UPDATE nodes SET centrality = 1.25 WHERE id = ?", ("f::one",))
        centrality_delta = conn.total_changes - before_centrality
        assert centrality_delta == 1

        # By contrast, updating an FTS-indexed column must fire nodes_au (additional FTS5 writes)
        before_name = conn.total_changes
        conn.execute("UPDATE nodes SET name = 'compute_one_v2' WHERE id = ?", ("f::one",))
        name_delta = conn.total_changes - before_name
        assert name_delta > 1

    _assert_fts_integrity(db)
    assert [r["id"] for r in db.search_lexical("compute_one_v2")] == ["f::one"]


def test_explain_query_plan_has_no_full_fts5_scan(tmp_path: Path) -> None:
    """File deletion uses idx_nodes_file_path and lexical search joins nodes by rowid."""
    db = IndexerDB(str(tmp_path / "eqp.db"))
    db.upsert_node(_make_node("m::fn", "parse_config", "src/m.py"))

    with db._get_conn() as conn:
        delete_plan = [
            row["detail"]
            for row in conn.execute(
                "EXPLAIN QUERY PLAN DELETE FROM nodes WHERE file_path = ?", ("src/m.py",)
            ).fetchall()
        ]
        joined_delete_plan = " | ".join(delete_plan)
        assert "idx_nodes_file_path" in joined_delete_plan
        assert "SCAN nodes_fts" not in joined_delete_plan

        search_plan = [
            row["detail"]
            for row in conn.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT n.id, bm25(nodes_fts) as rank
                FROM nodes_fts f
                JOIN nodes n ON f.rowid = n.rowid
                WHERE nodes_fts MATCH ?
                ORDER BY rank
                LIMIT 10
                """,
                ('"parse"*',),
            ).fetchall()
        ]
        joined_search_plan = " | ".join(search_plan)
        assert "INTEGER PRIMARY KEY (rowid=?)" in joined_search_plan


def test_legacy_nodes_fts_migration_and_idempotency(tmp_path: Path) -> None:
    """Opening a legacy DB migrates nodes_fts to external-content FTS5 and rebuilds index."""
    db_file = tmp_path / "legacy.db"

    # Build a pre-migration database with legacy nodes_fts (node_id UNINDEXED, no content='nodes')
    raw = sqlite3.connect(str(db_file))
    try:
        raw.executescript(
            """
            CREATE TABLE nodes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                qualified_name TEXT NOT NULL,
                parent_id TEXT,
                kind TEXT,
                file_path TEXT NOT NULL,
                start_line INTEGER,
                end_line INTEGER,
                signature TEXT,
                docstring TEXT,
                decorators TEXT,
                visibility TEXT,
                centrality REAL DEFAULT 0.0
            );
            CREATE VIRTUAL TABLE nodes_fts USING fts5(
                node_id UNINDEXED,
                name,
                qualified_name,
                signature,
                docstring,
                file_path
            );
            INSERT INTO nodes (
                id, name, qualified_name, kind, file_path, start_line, end_line,
                signature, docstring, centrality
            ) VALUES
                ('legacy::1', 'verify_token', 'Auth.verify_token', 'function',
                 'src/auth.py', 10, 25, '(tok: str) -> bool',
                 'Verify cryptographic JWT signature.', 0.5),
                ('legacy::2', 'load_schema', 'DB.load_schema', 'function',
                 'src/db.py', 1, 15, '() -> None',
                 NULL, 0.0);
            INSERT INTO nodes_fts (node_id, name, qualified_name, signature, docstring, file_path)
            VALUES ('legacy::1', 'verify_token', 'Auth.verify_token', '(tok: str) -> bool',
                    'Verify cryptographic JWT signature.', 'src/auth.py');
            """
        )
        raw.commit()
    finally:
        raw.close()

    # Initialize IndexerDB concurrently from multiple threads to verify safe idempotent migration
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        dbs = list(pool.map(lambda _: IndexerDB(str(db_file)), range(4)))

    db = dbs[0]
    with db._get_conn() as conn:
        fts_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nodes_fts'"
        ).fetchone()["sql"]
        normalized_sql = "".join(fts_sql.lower().split()).replace('"', "'")
        assert "content='nodes'" in normalized_sql
        assert "content_rowid='rowid'" in normalized_sql

        triggers = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'nodes'"
            ).fetchall()
        }
        assert {"nodes_ai", "nodes_ad", "nodes_au"}.issubset(triggers)

    _assert_fts_integrity(db)

    # Both rows (including legacy::2 which was missing from legacy nodes_fts) must now be searchable
    jwt_hits = db.search_lexical("cryptographic JWT")
    assert [r["id"] for r in jwt_hits] == ["legacy::1"]
    schema_hits = db.search_lexical("load_schema")
    assert [r["id"] for r in schema_hits] == ["legacy::2"]

    # Re-initializing again is a safe no-op
    db_again = IndexerDB(str(db_file))
    _assert_fts_integrity(db_again)
    assert [r["id"] for r in db_again.search_lexical("verify_token")] == ["legacy::1"]


def test_search_lexical_contract_and_fallback(tmp_path: Path) -> None:
    """search_lexical preserves returned keys, BM25 ordering, and AND -> OR fallback."""
    db = IndexerDB(str(tmp_path / "search_contract.db"))
    db.upsert_node(
        _make_node(
            "n::exact",
            "payment_gateway",
            "src/pay.py",
            qualified_name="PaymentGateway.payment_gateway",
            signature="(amount: int) -> Receipt",
            docstring="Process payment gateway charge.",
        )
    )
    db.upsert_node(
        _make_node(
            "n::partial",
            "invoice_builder",
            "src/inv.py",
            qualified_name="InvoiceBuilder.invoice_builder",
            signature="(items: list) -> Invoice",
            docstring="Build customer invoice without gateway.",
        )
    )

    # Multi-token query where AND fails and OR fallback matches n::exact
    results = db.search_lexical("payment nonexistent_token", limit=10)
    assert len(results) == 1
    assert results[0]["id"] == "n::exact"
    expected_keys = {
        "id",
        "name",
        "qualified_name",
        "kind",
        "file_path",
        "start_line",
        "end_line",
        "signature",
        "docstring",
        "centrality",
        "rank",
    }
    assert set(results[0].keys()) == expected_keys
    assert isinstance(results[0]["rank"], float)


def test_regression_external_content_fts5_and_no_node_id_predicates(tmp_path: Path) -> None:
    """Regression guard: nodes_fts uses content='nodes' and db.py has no WHERE node_id on FTS5."""
    db = IndexerDB(str(tmp_path / "regression.db"))
    with db._get_conn() as conn:
        fts_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nodes_fts'"
        ).fetchone()["sql"]
        normalized_sql = "".join(fts_sql.lower().split()).replace('"', "'")
        assert "content='nodes'" in normalized_sql
        assert "content_rowid='rowid'" in normalized_sql

    repo_root = Path(__file__).resolve().parent.parent
    db_py_src = (repo_root / "src" / "vibetrace" / "indexer" / "db.py").read_text(encoding="utf-8")
    assert not re.search(
        r"DELETE\s+FROM\s+nodes_fts\b.*?\bWHERE\s+node_id\b", db_py_src, re.IGNORECASE | re.DOTALL
    )
    assert "INSERT OR REPLACE INTO nodes" not in db_py_src
