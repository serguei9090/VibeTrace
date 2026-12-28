"""Tests for staged AST search with expression indexes and FTS5 trigram substring lookup."""

from __future__ import annotations

import concurrent.futures
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from vibetrace.indexer.db import IndexerDB, Node
from vibetrace.indexer.db_ast_search import (
    _TIER0_NAME_SQL,
    _TIER0_QNAME_SQL,
    _TIER1_NAME_BOUNDED_SQL,
    _TIER1_QNAME_BOUNDED_SQL,
    _TIER2_TRIGRAM_BOUNDED_SQL,
    _prefix_upper_bound,
    _sqlite_lower,
)

EXPECTED_COLUMNS = {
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
    "match_tier",
}


def _baseline_search_ast(db: IndexerDB, query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Reference baseline SQL implementation of search_ast_exact_or_prefix."""
    q = query.strip().removesuffix("()").strip()
    if not q or limit <= 0:
        return []
    sql = """
        SELECT id, name, qualified_name, kind, file_path,
               start_line, end_line, signature, docstring, centrality,
               CASE
                   WHEN LOWER(qualified_name) = LOWER(?)
                     OR LOWER(name) = LOWER(?) THEN 0
                   WHEN LOWER(name) LIKE LOWER(?) ESCAPE '\\'
                     OR LOWER(qualified_name) LIKE LOWER(?) ESCAPE '\\' THEN 1
                   ELSE 2
               END AS match_tier
        FROM nodes
        WHERE LOWER(name) LIKE LOWER(?) ESCAPE '\\'
           OR LOWER(qualified_name) LIKE LOWER(?) ESCAPE '\\'
           OR LOWER(signature) LIKE LOWER(?) ESCAPE '\\'
        ORDER BY match_tier ASC, centrality DESC, LENGTH(qualified_name) ASC
        LIMIT ?
    """
    escaped_q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    prefix = f"{escaped_q}%"
    sub = f"%{escaped_q}%"
    with db._get_conn() as conn:
        cursor = conn.execute(sql, (q, q, prefix, prefix, sub, sub, sub, limit))
        return [dict(r) for r in cursor.fetchall()]


def _assert_trigram_integrity(db: IndexerDB) -> None:
    """Run SQLite FTS5 integrity-check on nodes_ast_trigram."""
    with db._get_conn() as conn:
        conn.execute("INSERT INTO nodes_ast_trigram(nodes_ast_trigram) VALUES('integrity-check')")


def _build_corpus_db(tmp_path: Path) -> IndexerDB:
    db = IndexerDB(str(tmp_path / "ast_corpus.db"))
    nodes = [
        Node(
            id="n::exact_low",
            name="parse",
            qualified_name="pkg.sub.parse",
            kind="function",
            file_path="src/pkg/sub.py",
            start_line=1,
            end_line=10,
            signature="(raw: str) -> dict",
            docstring="Low-centrality exact match.",
            centrality=1.0,
        ),
        Node(
            id="n::exact_high",
            name="Parse",
            qualified_name="core.Parse",
            kind="function",
            file_path="src/core.py",
            start_line=5,
            end_line=20,
            signature="(text: str) -> Node",
            docstring="High-centrality exact match with mixed case.",
            centrality=4.5,
        ),
        Node(
            id="n::exact_qname",
            name="execute",
            qualified_name="parse",
            kind="method",
            file_path="src/alt.py",
            start_line=2,
            end_line=8,
            signature="(buf: bytes) -> None",
            docstring="Exact match via qualified_name only.",
            centrality=2.0,
        ),
        Node(
            id="n::prefix_short",
            name="parse_json",
            qualified_name="io.parse_json",
            kind="function",
            file_path="src/io.py",
            start_line=10,
            end_line=30,
            signature="(data: str) -> Any",
            centrality=3.0,
        ),
        Node(
            id="n::prefix_long",
            name="parse_json_stream",
            qualified_name="io.streaming.parse_json_stream",
            kind="function",
            file_path="src/io_stream.py",
            start_line=1,
            end_line=25,
            signature="(stream: IO) -> Iterator",
            centrality=3.0,
        ),
        Node(
            id="n::prefix_qname",
            name="decode",
            qualified_name="ParseEngine.decode",
            kind="method",
            file_path="src/engine.py",
            start_line=15,
            end_line=40,
            signature="(payload: bytes) -> str",
            centrality=3.5,
        ),
        Node(
            id="n::sub_name",
            name="fast_parse_header",
            qualified_name="http.fast_parse_header",
            kind="function",
            file_path="src/http.py",
            start_line=1,
            end_line=12,
            signature="(hdr: bytes) -> tuple",
            centrality=2.5,
        ),
        Node(
            id="n::sub_sig",
            name="dispatch_event",
            qualified_name="bus.dispatch_event",
            kind="function",
            file_path="src/bus.py",
            start_line=20,
            end_line=50,
            signature='(parser_cfg: "ParseConfig", mode: str = "100%") -> bool',
            centrality=5.0,
        ),
        Node(
            id="n::underscore",
            name="_resolve_target",
            qualified_name="mod._resolve_target",
            kind="function",
            file_path="src/mod.py",
            start_line=1,
            end_line=5,
            signature="(path: str) -> Path",
            centrality=1.5,
        ),
        Node(
            id="n::no_underscore",
            name="xresolve_target",
            qualified_name="mod.xresolve_target",
            kind="function",
            file_path="src/mod.py",
            start_line=10,
            end_line=15,
            signature="(path: str) -> Path",
            centrality=6.0,
        ),
        Node(
            id="n::percent",
            name="format_100%_ok",
            qualified_name="fmt.format_100%_ok",
            kind="function",
            file_path="src/fmt.py",
            start_line=1,
            end_line=5,
            signature="(val: float) -> str",
            centrality=1.0,
        ),
        Node(
            id="n::backslash",
            name="win\\path_join",
            qualified_name="os_util.win\\path_join",
            kind="function",
            file_path="src/os_util.py",
            start_line=1,
            end_line=5,
            signature="(a: str, b: str) -> str",
            centrality=1.2,
        ),
        Node(
            id="n::punct",
            name="route::v1-handler",
            qualified_name="api::route::v1-handler",
            kind="function",
            file_path="src/api.py",
            start_line=1,
            end_line=5,
            signature="(items: list[str]) -> dict[str, int]",
            centrality=0.8,
        ),
        Node(
            id="n::short_xy",
            name="xy",
            qualified_name="math.xy",
            kind="function",
            file_path="src/math.py",
            start_line=1,
            end_line=3,
            signature="(a: int) -> int",
            centrality=0.5,
        ),
        Node(
            id="n::short_sub",
            name="compute_xy_norm",
            qualified_name="math.compute_xy_norm",
            kind="function",
            file_path="src/math.py",
            start_line=5,
            end_line=10,
            signature="(v: list) -> float",
            centrality=2.2,
        ),
        Node(
            id="n::null_sig",
            name="orphan_symbol",
            qualified_name="misc.orphan_symbol",
            kind="variable",
            file_path="src/misc.py",
            start_line=1,
            end_line=1,
            signature=None,
            docstring=None,
            centrality=0.1,
        ),
    ]
    for node in nodes:
        db.upsert_node(node)
    return db


def _row_signature(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """Extract deterministic comparison tuples preserving ordering and tier metadata."""
    return [(r["id"], r["match_tier"], r["centrality"], len(r["qualified_name"])) for r in rows]


@pytest.mark.parametrize(
    ("query", "limit"),
    [
        ("parse", 20),
        ("PARSE", 20),
        ("parse()", 20),
        ("  Parse()  ", 20),
        ("parse", 2),
        ("parse", 4),
        ("parse", 6),
        ("parse_json", 20),
        ("ParseEngine.", 20),
        ("parse_header", 20),
        ("ParseConfig", 20),
        ('"ParseConfig"', 20),
        ("_resolve", 20),
        ("100%", 20),
        ("win\\path", 20),
        ("v1-handler", 20),
        ("list[str]", 20),
        ("xy", 20),
        ("xy", 1),
        ("z", 20),
        ("a", 5),
        ("nonexistent_symbol_xyz", 20),
        ("", 20),
        ("   ", 20),
        ("()", 20),
    ],
)
def test_staged_search_matches_baseline_equivalence(tmp_path: Path, query: str, limit: int) -> None:
    """Staged search returns identical rows, columns, tiers, and ordering as baseline SQL."""
    db = _build_corpus_db(tmp_path)
    expected = _baseline_search_ast(db, query, limit=limit)
    actual = db.search_ast_exact_or_prefix(query, limit=limit)

    assert _row_signature(actual) == _row_signature(expected)
    for row in actual:
        assert set(row.keys()) == EXPECTED_COLUMNS


def test_staged_search_wildcard_and_punctuation_literal_matching(tmp_path: Path) -> None:
    """Wildcard characters (_, %, \\) and quotes match literally without false positives."""
    db = _build_corpus_db(tmp_path)

    underscore_ids = [r["id"] for r in db.search_ast_exact_or_prefix("_resolve", limit=10)]
    assert underscore_ids == ["n::underscore"]

    pct_ids = {r["id"] for r in db.search_ast_exact_or_prefix("100%", limit=10)}
    assert pct_ids == {"n::percent", "n::sub_sig"}

    bs_ids = [r["id"] for r in db.search_ast_exact_or_prefix("win\\path", limit=10)]
    assert bs_ids == ["n::backslash"]


def test_trigram_migration_from_existing_db_and_idempotency(tmp_path: Path) -> None:
    """Opening an existing DB without nodes_ast_trigram creates, populates, and validates it."""
    db_file = tmp_path / "pre_trigram.db"

    # Create a pre-migration DB with nodes and nodes_fts, but no nodes_ast_trigram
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
                name, qualified_name, signature, docstring, file_path,
                content='nodes', content_rowid='rowid'
            );
            INSERT INTO nodes (
                id, name, qualified_name, kind, file_path, start_line, end_line,
                signature, docstring, centrality
            ) VALUES
                ('mig::1', 'compute_hmac_digest', 'Crypto.compute_hmac_digest', 'function',
                 'src/crypto.py', 1, 20, '(secret: bytes) -> str', 'HMAC digest', 2.0),
                ('mig::2', 'verify_payload', 'Auth.verify_payload', 'function',
                 'src/auth.py', 10, 30, '(token_bucket: Bucket) -> bool', NULL, 1.5);
            INSERT INTO nodes_fts(nodes_fts) VALUES('rebuild');
            """
        )
        raw.commit()
    finally:
        raw.close()

    # Open concurrently from multiple threads to verify atomic, race-free migration
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        dbs = list(pool.map(lambda _: IndexerDB(str(db_file)), range(4)))

    db = dbs[0]
    with db._get_conn() as conn:
        trigram_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nodes_ast_trigram'"
        ).fetchone()["sql"]
        normalized = "".join(trigram_sql.lower().split()).replace('"', "'")
        assert "content='nodes'" in normalized
        assert "content_rowid='rowid'" in normalized
        assert "tokenize='trigram'" in normalized

        triggers = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'nodes'"
            ).fetchall()
        }
        assert {"nodes_trigram_ai", "nodes_trigram_ad", "nodes_trigram_au"}.issubset(triggers)

    _assert_trigram_integrity(db)

    # Existing rows must be searchable via mid-token substring and signature substring
    assert [r["id"] for r in db.search_ast_exact_or_prefix("hmac_dig", limit=10)] == ["mig::1"]
    assert [r["id"] for r in db.search_ast_exact_or_prefix("token_bucket", limit=10)] == ["mig::2"]

    # Reopening an already-migrated DB must be idempotent and must not rebuild nodes_ast_trigram
    with patch.object(IndexerDB, "_migrate_nodes_ast_trigram") as mock_migrate:
        db_reopened = IndexerDB(str(db_file))
        mock_migrate.assert_not_called()

    _assert_trigram_integrity(db_reopened)
    assert [r["id"] for r in db_reopened.search_ast_exact_or_prefix("hmac_dig", limit=10)] == [
        "mig::1"
    ]


def test_trigram_integrity_across_mutations_and_centrality(tmp_path: Path) -> None:
    """Insert, update, delete, and centrality updates keep nodes_ast_trigram valid."""
    db = IndexerDB(str(tmp_path / "trigram_mut.db"))
    n1 = Node(
        id="m::1",
        name="alpha_worker",
        qualified_name="App.alpha_worker",
        kind="function",
        file_path="src/app.py",
        signature="(job_id: str) -> None",
    )
    db.upsert_node(n1)
    _assert_trigram_integrity(db)
    assert [r["id"] for r in db.search_ast_exact_or_prefix("alpha_work")] == ["m::1"]

    # Rename node via upsert_node
    n1_v2 = Node(
        id="m::1",
        name="beta_worker",
        qualified_name="App.beta_worker",
        kind="function",
        file_path="src/app.py",
        signature="(task_uuid: str) -> bool",
    )
    db.upsert_node(n1_v2)
    _assert_trigram_integrity(db)
    assert db.search_ast_exact_or_prefix("alpha_work") == []
    assert [r["id"] for r in db.search_ast_exact_or_prefix("task_uuid")] == ["m::1"]

    # Centrality-only update must not fire trigram trigger
    with db._get_conn() as conn:
        before = conn.total_changes
        conn.execute("UPDATE nodes SET centrality = 3.5 WHERE id = ?", ("m::1",))
        assert conn.total_changes - before == 1
    _assert_trigram_integrity(db)

    # Clear file removes trigram entries cleanly
    db.clear_file("src/app.py")
    _assert_trigram_integrity(db)
    assert db.search_ast_exact_or_prefix("beta_work") == []


def test_explain_query_plan_never_scans_nodes_for_staged_queries(tmp_path: Path) -> None:
    """EXPLAIN QUERY PLAN for exact, prefix, and 3+ char substring queries must not SCAN nodes."""
    db = _build_corpus_db(tmp_path)
    q = "parse"
    q_lower = _sqlite_lower(q)
    upper = _prefix_upper_bound(q_lower)
    assert upper is not None
    sub = f"%{q_lower}%"
    phrase = f'"{q}"'

    plan_checks = [
        ("tier0_name", _TIER0_NAME_SQL, (q_lower, 20), "idx_nodes_lower_name_centrality"),
        ("tier0_qname", _TIER0_QNAME_SQL, (q_lower, 20), "idx_nodes_lower_qname_centrality"),
        (
            "tier1_name",
            _TIER1_NAME_BOUNDED_SQL,
            (q_lower, upper, q_lower, q_lower, 20),
            "idx_nodes_lower_name_centrality",
        ),
        (
            "tier1_qname",
            _TIER1_QNAME_BOUNDED_SQL,
            (q_lower, upper, q_lower, q_lower, 20),
            "idx_nodes_lower_qname_centrality",
        ),
        (
            "tier2_trigram",
            _TIER2_TRIGRAM_BOUNDED_SQL,
            (phrase, sub, sub, sub, q_lower, upper, q_lower, upper, 20),
            "INTEGER PRIMARY KEY (rowid=?)",
        ),
    ]

    with db._get_conn() as conn:
        for label, sql, params, expected_fragment in plan_checks:
            details = [
                row["detail"]
                for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
            ]
            joined = " | ".join(details)
            assert "SCAN nodes" not in joined, f"{label} performed full table scan: {joined}"
            assert expected_fragment in joined, (
                f"{label} missing expected index fragment {expected_fragment!r}: {joined}"
            )
