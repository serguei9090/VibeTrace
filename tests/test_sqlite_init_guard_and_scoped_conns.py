"""Regression tests for IndexerDB schema init guard and scoped SQLite connection reuse."""

from __future__ import annotations

import concurrent.futures
import sqlite3
import struct
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import pytest

from tests.api_test_helpers import AuthenticatedTestClient
from vibetrace.docs.chunker import HeadingChunk
from vibetrace.docs.db import DocDB
from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.models import Edge, Node
from vibetrace.services.hybrid_search import hybrid_search

T = TypeVar("T")


def _count_connects(monkeypatch: pytest.MonkeyPatch, fn: Callable[[], T]) -> tuple[int, T]:
    """Run fn while counting sqlite3.connect invocations."""
    orig_connect = sqlite3.connect
    calls = 0

    def tracked_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        nonlocal calls
        calls += 1
        return orig_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", tracked_connect)
    result = fn()
    return calls, result


def _populate_sample_graph(db: IndexerDB) -> None:
    nodes = [
        Node(
            id="node_entry",
            name="entry",
            qualified_name="app.entry",
            kind="function",
            file_path="src/app.py",
            start_line=1,
            end_line=10,
            signature="def entry() -> None",
            docstring="Application entry point.",
            centrality=0.8,
        ),
        Node(
            id="node_compute",
            name="compute",
            qualified_name="core.compute",
            kind="function",
            file_path="src/core.py",
            start_line=1,
            end_line=12,
            signature="def compute(x: int) -> int",
            docstring="Compute core metric.",
            centrality=0.9,
        ),
        Node(
            id="node_helper",
            name="helper",
            qualified_name="util.helper",
            kind="function",
            file_path="src/util.py",
            start_line=1,
            end_line=8,
            signature="def helper(v: int) -> int",
            docstring="Helper routine.",
            centrality=0.4,
        ),
    ]
    with db.connection_scope():
        for node in nodes:
            db.upsert_node(node)
        db.upsert_edge(
            Edge(
                from_node_id="node_entry",
                to_node_id="node_compute",
                relation_type="calls",
                call_line=5,
            )
        )
        db.upsert_edge(
            Edge(
                from_node_id="node_compute",
                to_node_id="node_helper",
                relation_type="calls",
                call_line=8,
            )
        )
        db.update_file_hash("src/app.py", "hash_app", 1.0)
        db.update_file_hash("src/core.py", "hash_core", 1.0)
        db.update_file_hash("src/util.py", "hash_util", 1.0)


def test_indexer_db_init_cache_skips_repeat_init_and_uses_single_conn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First init uses 1 conn; second IndexerDB call skips _init_db with 0 connects."""
    db_path = tmp_path / "cached.db"
    IndexerDB.invalidate_init_cache(db_path)

    init_calls = 0
    orig_init_db = IndexerDB._init_db

    def tracked_init_db(self: IndexerDB) -> None:
        nonlocal init_calls
        init_calls += 1
        orig_init_db(self)

    monkeypatch.setattr(IndexerDB, "_init_db", tracked_init_db)

    first_conns, _db1 = _count_connects(monkeypatch, lambda: IndexerDB(db_path))
    assert init_calls == 1
    assert first_conns == 1

    second_conns, _db2 = _count_connects(monkeypatch, lambda: IndexerDB(db_path))
    assert init_calls == 1
    assert second_conns == 0

    # Verify repeated instantiations are fast (sub-millisecond)
    t0 = time.perf_counter()
    for _ in range(20):
        IndexerDB(db_path)
    avg_ms = ((time.perf_counter() - t0) * 1000.0) / 20.0
    assert avg_ms < 1.0


def test_indexer_db_reinitializes_when_file_deleted_and_recreated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting and recreating a DB file at the same path must trigger _init_db again."""
    db_path = tmp_path / "recreated.db"
    IndexerDB.invalidate_init_cache(db_path)

    init_calls = 0
    orig_init_db = IndexerDB._init_db

    def tracked_init_db(self: IndexerDB) -> None:
        nonlocal init_calls
        init_calls += 1
        orig_init_db(self)

    monkeypatch.setattr(IndexerDB, "_init_db", tracked_init_db)

    IndexerDB(db_path)
    assert init_calls == 1

    # Remove DB and WAL/SHM sidecars, then recreate via IndexerDB
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    db2 = IndexerDB(db_path)
    assert init_calls == 2

    with db2._get_conn() as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert {"nodes", "edges", "nodes_fts", "nodes_ast_trigram"}.issubset(tables)

    # Also handle unlink + pre-created 0-byte placeholder file
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()
    db_path.write_bytes(b"")

    db3 = IndexerDB(db_path)
    assert init_calls == 3
    assert db3.get_node("missing") is None


def test_indexer_db_invalidate_init_cache_forces_reinit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """invalidate_init_cache(db_path) and invalidate_init_cache() must force _init_db to re-run."""
    db_path = tmp_path / "invalidate.db"
    IndexerDB.invalidate_init_cache(db_path)

    init_calls = 0
    orig_init_db = IndexerDB._init_db

    def tracked_init_db(self: IndexerDB) -> None:
        nonlocal init_calls
        init_calls += 1
        orig_init_db(self)

    monkeypatch.setattr(IndexerDB, "_init_db", tracked_init_db)

    IndexerDB(db_path)
    assert init_calls == 1

    IndexerDB(db_path)
    assert init_calls == 1

    IndexerDB.invalidate_init_cache(db_path)
    IndexerDB(db_path)
    assert init_calls == 2

    IndexerDB.invalidate_init_cache()
    IndexerDB(db_path)
    assert init_calls == 3


def test_indexer_db_memory_bypasses_init_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """In-memory and mode=memory URI databases must always run _init_db."""
    init_calls = 0
    orig_init_db = IndexerDB._init_db

    def tracked_init_db(self: IndexerDB) -> None:
        nonlocal init_calls
        init_calls += 1
        orig_init_db(self)

    monkeypatch.setattr(IndexerDB, "_init_db", tracked_init_db)

    m1 = IndexerDB(":memory:")
    m2 = IndexerDB(":memory:")
    m3 = IndexerDB("file:memdb_guard_test?mode=memory&cache=shared")
    try:
        assert init_calls == 3
    finally:
        m1.close()
        m2.close()
        m3.close()


def test_indexer_db_init_cache_thread_safety(tmp_path: Path) -> None:
    """Concurrent threads instantiating IndexerDB on the same path succeed cleanly."""
    db_path = tmp_path / "concurrent.db"
    IndexerDB.invalidate_init_cache(db_path)

    def _open(_idx: int) -> bool:
        db = IndexerDB(db_path)
        return db.get_node("nonexistent") is None

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_open, range(12)))
    assert all(results)


def test_doc_db_connection_scope_and_search_vector_rust_single_conn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DocDB.connection_scope is reentrant/thread-isolated; _search_vector_rust uses 1 conn."""
    doc_db = DocDB(tmp_path / "docs.db")
    dim = 64
    vec = [1.0 / (dim**0.5)] * dim
    chunk = HeadingChunk(
        title="Search",
        heading_path="Guide > Search",
        start_line=1,
        end_line=10,
        content="Scoped SQLite connections reduce latency.",
    )
    doc_db.upsert_chunks("docs", "guide.md", 1.0, [chunk], embeddings=[vec])

    # 1. Reentrancy and deterministic close
    def _nested() -> sqlite3.Connection:
        with doc_db.connection_scope() as outer:
            with doc_db.connection_scope() as inner:
                assert inner is outer
                assert doc_db.get_file_mtime("docs", "guide.md") == 1.0
            assert len(doc_db.search_bm25("Scoped SQLite")) == 1
            return outer

    scope_conns, closed_conn = _count_connects(monkeypatch, _nested)
    assert scope_conns == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        closed_conn.execute("SELECT 1")

    # 2. Exception closes connection cleanly
    leaked: list[sqlite3.Connection] = []

    def _raise_in_doc_scope() -> None:
        with doc_db.connection_scope() as c:
            leaked.append(c)
            raise RuntimeError("doc-boom")

    with pytest.raises(RuntimeError, match="doc-boom"):
        _raise_in_doc_scope()
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        leaked[0].execute("SELECT 1")

    # 3. _search_vector_rust opens at most 1 SQLite connection
    def _fake_rust_search(
        norm_q: list[float],
        candidates: list[tuple[str, bytes]],
        d: int,
        limit: int,
    ) -> list[tuple[str, float]]:
        assert d == dim
        assert len(candidates) == 1
        assert len(candidates[0][1]) == len(struct.pack(f"{dim}f", *vec))
        return [(candidates[0][0], 0.99)]

    q_norm = sum(x * x for x in vec) ** 0.5
    rust_conns, hits = _count_connects(
        monkeypatch,
        lambda: doc_db._search_vector_rust(vec, q_norm, dim, "docs", 5, _fake_rust_search),
    )
    assert rust_conns == 1
    assert len(hits) == 1
    assert hits[0]["file_path"] == "guide.md"

    # 4. Concurrent threads get isolated scoped connections
    def _worker(_idx: int) -> int:
        with doc_db.connection_scope():
            return len(doc_db.search_bm25("Scoped"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        worker_results = list(pool.map(_worker, range(8)))
    assert worker_results == [1] * 8


def test_single_connection_per_request_for_hybrid_search_and_api_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hybrid_search() and multi-query API endpoints must each open at most 1 SQLite connection."""
    import vibetrace.server_api as server_api

    db_dir = tmp_path / ".vibetrace"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "vibetrace.db"
    db = IndexerDB(db_path)
    _populate_sample_graph(db)

    # 1. hybrid_search() opens at most 1 connection
    hs_conns, hs_results = _count_connects(
        monkeypatch, lambda: hybrid_search(db, "compute", limit=10)
    )
    assert hs_conns <= 1
    assert any(r.name == "compute" for r in hs_results)

    # 2. FastAPI endpoints open at most 1 connection each
    monkeypatch.setattr(server_api, "db", db)
    monkeypatch.setattr(server_api, "project_root", str(tmp_path))
    client = AuthenticatedTestClient(server_api.app)

    nb_conns, nb_resp = _count_connects(
        monkeypatch, lambda: client.get("/api/node/node_compute/neighbors")
    )
    assert nb_resp.status_code == 200
    assert nb_conns <= 1
    nb_data = nb_resp.json()
    assert nb_data["caller_count"] == 1
    assert nb_data["callee_count"] == 1

    search_conns, search_resp = _count_connects(
        monkeypatch, lambda: client.get("/api/search", params={"q": "compute"})
    )
    assert search_resp.status_code == 200
    assert search_conns <= 1
    assert len(search_resp.json()) >= 1

    hybrid_api_conns, hybrid_api_resp = _count_connects(
        monkeypatch, lambda: client.get("/api/search", params={"q": "compute", "hybrid": "true"})
    )
    assert hybrid_api_resp.status_code == 200
    assert hybrid_api_conns <= 1
    assert len(hybrid_api_resp.json()) >= 1

    impact_conns, impact_resp = _count_connects(
        monkeypatch, lambda: client.get("/api/impact", params={"file_path": "src/util.py"})
    )
    assert impact_resp.status_code == 200
    assert impact_conns <= 1

    deps_conns, deps_resp = _count_connects(
        monkeypatch, lambda: client.get("/api/dependencies", params={"file_path": "src/app.py"})
    )
    assert deps_resp.status_code == 200
    assert deps_conns <= 1

    summary_conns, summary_resp = _count_connects(
        monkeypatch, lambda: client.get("/api/summary", params={"file_path": "src/core.py"})
    )
    assert summary_resp.status_code == 200
    assert summary_conns <= 1
