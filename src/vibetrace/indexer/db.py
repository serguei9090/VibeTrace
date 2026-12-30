import json
import logging
import math
import os
import sqlite3
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, ClassVar

from vibetrace.indexer.db_graph_queries import (
    _GRAPH_NODE_COLUMNS_NO_DOCSTRING,
    _SQL_IN_CHUNK_SIZE,
    DBGraphQueriesMixin,
)
from vibetrace.indexer.db_queries import DBQueriesMixin, _clean_path
from vibetrace.indexer.db_retry import with_write_retry
from vibetrace.indexer.models import Edge, Node

logger = logging.getLogger(__name__)

__all__ = ["Edge", "IndexerDB", "Node", "_clean_path", "with_write_retry"]

_UPSERT_NODE_SQL = """
INSERT INTO nodes (
    id, name, qualified_name, parent_id, kind, file_path,
    start_line, end_line, signature, docstring,
    decorators, visibility, centrality
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    name = excluded.name,
    qualified_name = excluded.qualified_name,
    parent_id = excluded.parent_id,
    kind = excluded.kind,
    file_path = excluded.file_path,
    start_line = excluded.start_line,
    end_line = excluded.end_line,
    signature = excluded.signature,
    docstring = excluded.docstring,
    decorators = excluded.decorators,
    visibility = excluded.visibility,
    centrality = excluded.centrality
"""

_NODES_FTS_CREATE_SQL = """
CREATE VIRTUAL TABLE nodes_fts USING fts5(
    name,
    qualified_name,
    signature,
    docstring,
    file_path,
    content='nodes',
    content_rowid='rowid'
)
"""

_NODES_FTS_TRIGGERS_SQL = (
    """
    CREATE TRIGGER nodes_ai AFTER INSERT ON nodes BEGIN
        INSERT INTO nodes_fts(rowid, name, qualified_name, signature, docstring, file_path)
        VALUES (
            new.rowid, new.name, new.qualified_name, new.signature, new.docstring, new.file_path
        );
    END
    """,
    """
    CREATE TRIGGER nodes_ad AFTER DELETE ON nodes BEGIN
        INSERT INTO nodes_fts(
            nodes_fts, rowid, name, qualified_name, signature, docstring, file_path
        )
        VALUES (
            'delete', old.rowid, old.name, old.qualified_name,
            old.signature, old.docstring, old.file_path
        );
    END
    """,
    """
    CREATE TRIGGER nodes_au
    AFTER UPDATE OF name, qualified_name, signature, docstring, file_path ON nodes BEGIN
        INSERT INTO nodes_fts(
            nodes_fts, rowid, name, qualified_name, signature, docstring, file_path
        )
        VALUES (
            'delete', old.rowid, old.name, old.qualified_name,
            old.signature, old.docstring, old.file_path
        );
        INSERT INTO nodes_fts(rowid, name, qualified_name, signature, docstring, file_path)
        VALUES (
            new.rowid, new.name, new.qualified_name, new.signature, new.docstring, new.file_path
        );
    END
    """,
)


_NODES_AST_TRIGRAM_CREATE_SQL = """
CREATE VIRTUAL TABLE nodes_ast_trigram USING fts5(
    name,
    qualified_name,
    signature,
    content='nodes',
    content_rowid='rowid',
    tokenize='trigram'
)
"""

_NODES_AST_TRIGRAM_TRIGGERS_SQL = (
    """
    CREATE TRIGGER nodes_trigram_ai AFTER INSERT ON nodes BEGIN
        INSERT INTO nodes_ast_trigram(rowid, name, qualified_name, signature)
        VALUES (new.rowid, new.name, new.qualified_name, new.signature);
    END
    """,
    """
    CREATE TRIGGER nodes_trigram_ad AFTER DELETE ON nodes BEGIN
        INSERT INTO nodes_ast_trigram(nodes_ast_trigram, rowid, name, qualified_name, signature)
        VALUES ('delete', old.rowid, old.name, old.qualified_name, old.signature);
    END
    """,
    """
    CREATE TRIGGER nodes_trigram_au
    AFTER UPDATE OF name, qualified_name, signature ON nodes BEGIN
        INSERT INTO nodes_ast_trigram(nodes_ast_trigram, rowid, name, qualified_name, signature)
        VALUES ('delete', old.rowid, old.name, old.qualified_name, old.signature);
        INSERT INTO nodes_ast_trigram(rowid, name, qualified_name, signature)
        VALUES (new.rowid, new.name, new.qualified_name, new.signature);
    END
    """,
)


_SQLITE_CHUNK_SIZE = 500
_FTS_BULK_REBUILD_THRESHOLD = 500


def _iter_chunks(
    items: list[str], chunk_size: int = _SQLITE_CHUNK_SIZE
) -> Generator[list[str], None, None]:
    """Yield fixed-size slices to stay safely within SQLite parameter limits."""
    for i in range(0, len(items), chunk_size):
        yield items[i : i + chunk_size]


def _collect_outbound_targets(conn: sqlite3.Connection, node_ids: list[str]) -> set[str]:
    """Return distinct to_node_id targets referenced by outbound edges of node_ids."""
    targets: set[str] = set()
    for chunk in _iter_chunks(node_ids):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT DISTINCT to_node_id FROM edges WHERE from_node_id IN ({placeholders})",
            chunk,
        ).fetchall()
        for row in rows:
            if row[0] is not None:
                targets.add(row[0])
    return targets


def _prune_edge_targets(conn: sqlite3.Connection, candidate_ids: set[str]) -> None:
    """Delete candidate edge_targets rows that no longer have any matching edge."""
    if not candidate_ids:
        return
    for chunk in _iter_chunks(sorted(candidate_ids)):
        placeholders = ",".join("?" for _ in chunk)
        conn.execute(
            f"""
            DELETE FROM edge_targets
            WHERE target_id IN ({placeholders})
              AND NOT EXISTS (
                  SELECT 1 FROM edges WHERE edges.to_node_id = edge_targets.target_id
              )
            """,
            chunk,
        )


def _delete_taint_contracts(
    conn: sqlite3.Connection,
    file_paths: list[str],
    node_ids: list[str],
) -> None:
    """Delete function_taint_contracts via indexed prefix range and chunked exact node IDs."""
    for chunk in _iter_chunks(node_ids):
        placeholders = ",".join("?" for _ in chunk)
        conn.execute(
            f"DELETE FROM function_taint_contracts WHERE symbol_id IN ({placeholders})",
            chunk,
        )
    for fp in file_paths:
        if not fp:
            continue
        conn.execute(
            "DELETE FROM function_taint_contracts WHERE symbol_id >= ? AND symbol_id < ?",
            (f"{fp}:", f"{fp};"),
        )


def _suspend_nodes_fts_triggers(conn: sqlite3.Connection) -> None:
    """Drop row-level FTS5 and trigram triggers on nodes inside an active write transaction."""
    conn.execute("DROP TRIGGER IF EXISTS nodes_ai")
    conn.execute("DROP TRIGGER IF EXISTS nodes_ad")
    conn.execute("DROP TRIGGER IF EXISTS nodes_au")
    conn.execute("DROP TRIGGER IF EXISTS nodes_trigram_ai")
    conn.execute("DROP TRIGGER IF EXISTS nodes_trigram_ad")
    conn.execute("DROP TRIGGER IF EXISTS nodes_trigram_au")


def _restore_nodes_fts_triggers(conn: sqlite3.Connection) -> None:
    """Rebuild nodes_fts and nodes_ast_trigram from nodes and recreate triggers before commit."""
    conn.execute("INSERT INTO nodes_fts(nodes_fts) VALUES('rebuild')")
    for trigger_sql in _NODES_FTS_TRIGGERS_SQL:
        conn.execute(trigger_sql)
    conn.execute("INSERT INTO nodes_ast_trigram(nodes_ast_trigram) VALUES('rebuild')")
    for trigger_sql in _NODES_AST_TRIGRAM_TRIGGERS_SQL:
        conn.execute(trigger_sql)


def _is_external_content_fts(sql: str | None) -> bool:
    """Return True if a nodes_fts CREATE VIRTUAL TABLE statement uses content='nodes'."""
    if not sql:
        return False
    normalized = "".join(sql.lower().split()).replace('"', "'")
    return "content='nodes'" in normalized


def _is_external_content_trigram_fts(sql: str | None) -> bool:
    """Return True if nodes_ast_trigram uses content='nodes' and tokenize='trigram'."""
    if not sql:
        return False
    normalized = "".join(sql.lower().split()).replace('"', "'")
    return "content='nodes'" in normalized and "tokenize='trigram'" in normalized


class IndexerDB(DBGraphQueriesMixin, DBQueriesMixin):
    FTS_BULK_REBUILD_THRESHOLD: int = _FTS_BULK_REBUILD_THRESHOLD
    _INITIALIZED_DBS: ClassVar[set[tuple[str, int, int]]] = set()
    _INITIALIZED_DBS_LOCK: ClassVar[threading.Lock] = threading.Lock()

    @staticmethod
    def _get_db_file_identity(db_path: str | Path) -> tuple[str, int, int] | None:
        """Return (resolved_path, st_dev, st_ino) for an existing non-empty DB file, or None."""
        try:
            resolved = str(Path(db_path).resolve())
            st = os.stat(resolved)
        except OSError:
            return None
        if st.st_size == 0:
            return None
        return (resolved, st.st_dev, st.st_ino)

    @classmethod
    def invalidate_init_cache(cls, db_path: str | Path | None = None) -> None:
        """Invalidate cached schema-initialization entries for one DB path or all paths."""
        with cls._INITIALIZED_DBS_LOCK:
            if db_path is None:
                cls._INITIALIZED_DBS.clear()
                return
            resolved = str(Path(db_path).resolve())
            cls._INITIALIZED_DBS.difference_update(
                {entry for entry in cls._INITIALIZED_DBS if entry[0] == resolved}
            )

    def __init__(self, db_path: str | Path | None = None, vector_store: Any | None = None):
        if db_path is None:
            pkg_root = Path(__file__).resolve().parent.parent.parent.parent
            if (pkg_root / ".vibetrace").exists():
                context_dir = pkg_root / ".vibetrace"
            else:
                context_dir = pkg_root / "vibetrace_context"
            context_dir.mkdir(exist_ok=True)
            self.db_path = str(context_dir / "vibetrace.db")
        else:
            self.db_path = str(db_path)
            if self.db_path != ":memory:":
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._is_memory = self.db_path == ":memory:" or (
            isinstance(self.db_path, str) and "mode=memory" in self.db_path
        )
        self._mem_conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._local = threading.local()
        if self._is_memory:
            self._mem_conn = sqlite3.connect(
                self.db_path,
                timeout=30.0,
                uri="mode=memory" in str(self.db_path),
                check_same_thread=False,
            )
            self._mem_conn.row_factory = sqlite3.Row

        self.vector_store = vector_store
        if self._is_memory:
            self._init_db()
        else:
            db_identity = self._get_db_file_identity(self.db_path)
            needs_init = True
            if db_identity is not None:
                with self._INITIALIZED_DBS_LOCK:
                    if db_identity in self._INITIALIZED_DBS:
                        needs_init = False
            if needs_init:
                self._init_db()
                post_identity = self._get_db_file_identity(self.db_path)
                if post_identity is not None:
                    with self._INITIALIZED_DBS_LOCK:
                        self._INITIALIZED_DBS.add(post_identity)

    def _resolve_vector_store(self) -> None:
        if getattr(self, "vector_store", None) is not None:
            return
        try:
            if hasattr(self, "db_path") and self.db_path and self.db_path != ":memory:":
                p = Path(self.db_path).resolve()
                is_sub = p.parent.name in (".vibetrace", "vibetrace_context")
                root = p.parent.parent if is_sub else p.parent
                from vibetrace.config import load_config
                from vibetrace.indexer.vector_store import get_vector_store

                cfg = load_config(root)
                self.vector_store = get_vector_store(
                    root, cfg.vectors, project_name=cfg.project.name
                )
        except Exception:
            self.vector_store = None

    @contextmanager
    def connection_scope(self) -> Generator[sqlite3.Connection, None, None]:
        """Bind one SQLite connection to the current thread for the scope duration (reentrant)."""
        if getattr(self, "_is_memory", False) and self._mem_conn is not None:
            with self._lock:
                yield self._mem_conn
            return

        local = getattr(self, "_local", None)
        if local is None:
            local = threading.local()
            self._local = local

        existing: sqlite3.Connection | None = getattr(local, "scoped_conn", None)
        if existing is not None:
            yield existing
            return

        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA synchronous = NORMAL")
            local.scoped_conn = conn
            yield conn
        finally:
            local.scoped_conn = None
            conn.close()

    @contextmanager
    def _get_conn(self) -> Generator[sqlite3.Connection, None, None]:
        if getattr(self, "_is_memory", False) and self._mem_conn is not None:
            with self._lock:
                with self._mem_conn:
                    yield self._mem_conn
            return

        local = getattr(self, "_local", None)
        scoped_conn: sqlite3.Connection | None = (
            getattr(local, "scoped_conn", None) if local is not None else None
        )
        if scoped_conn is not None:
            with scoped_conn:
                yield scoped_conn
            return

        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA synchronous = NORMAL")
            with conn:
                yield conn
        finally:
            conn.close()

    def close(self) -> None:
        """Close connection resources if in-memory database is active."""
        if getattr(self, "_is_memory", False) and self._mem_conn is not None:
            try:
                self._mem_conn.close()
            except Exception:
                pass
            self._mem_conn = None

    @with_write_retry()
    def _init_db(self) -> None:
        """Initialize the database schema if it doesn't exist, applying migrations."""
        schema_path = Path(__file__).parent / "schema.sql"
        if not schema_path.exists():
            raise FileNotFoundError(f"Schema file not found at {schema_path}")

        with self.connection_scope():
            with self._get_conn() as conn:
                if not self._is_memory:
                    conn.execute("PRAGMA journal_mode = WAL")
                # Check if existing tables need column migrations before creating indexes
                try:
                    cursor = conn.execute("PRAGMA table_info(nodes)")
                    cols = {row["name"] for row in cursor.fetchall()}
                    if cols and "qualified_name" not in cols:
                        conn.execute("ALTER TABLE nodes ADD COLUMN qualified_name TEXT")
                        conn.execute(
                            "UPDATE nodes SET qualified_name = name WHERE qualified_name IS NULL"
                        )
                    if cols and "parent_id" not in cols:
                        conn.execute("ALTER TABLE nodes ADD COLUMN parent_id TEXT")
                    if cols and "centrality" not in cols:
                        conn.execute("ALTER TABLE nodes ADD COLUMN centrality REAL DEFAULT 0.0")
                except Exception as e:
                    logger.warning("Error running migration on nodes table: %s", e)

                try:
                    cursor = conn.execute("PRAGMA table_info(edges)")
                    edge_cols = {row["name"] for row in cursor.fetchall()}
                    if edge_cols and "call_line" not in edge_cols:
                        conn.execute("ALTER TABLE edges ADD COLUMN call_line INTEGER")
                    if edge_cols and "confidence" not in edge_cols:
                        conn.execute("ALTER TABLE edges ADD COLUMN confidence TEXT DEFAULT 'exact'")
                        conn.execute(
                            "UPDATE edges SET confidence = 'inferred' "
                            "WHERE to_node_id IN "
                            "(SELECT id FROM nodes WHERE file_path = 'external')"
                        )
                except Exception as e:
                    logger.warning("Error running migration on edges table: %s", e)

                has_nodes_table = (
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'nodes'"
                    ).fetchone()
                    is not None
                )
                fts_row = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nodes_fts'"
                ).fetchone()
                needs_fts_migration = fts_row is not None and not _is_external_content_fts(
                    fts_row["sql"]
                )
                trigram_row = conn.execute(
                    "SELECT sql FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'nodes_ast_trigram'"
                ).fetchone()
                needs_trigram_migration = has_nodes_table and (
                    trigram_row is None or not _is_external_content_trigram_fts(trigram_row["sql"])
                )
                if conn.in_transaction:
                    conn.commit()

            if needs_fts_migration:
                self._migrate_nodes_fts()
            if needs_trigram_migration:
                self._migrate_nodes_ast_trigram()

            with self._get_conn() as conn:
                with open(schema_path, encoding="utf-8") as f:
                    conn.executescript(f.read())

                try:
                    conn.execute("DROP INDEX IF EXISTS idx_edges_from")
                except Exception as e:
                    logger.warning("Error dropping redundant idx_edges_from index: %s", e)

                try:
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_nodes_centrality_kind "
                        "ON nodes(centrality DESC, kind)"
                    )
                except Exception as e:
                    logger.warning("Error creating centrality index on nodes table: %s", e)

    def _migrate_nodes_fts(self) -> None:
        """Atomically migrate legacy nodes_fts table to external-content FTS5 with triggers."""
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nodes_fts'"
            ).fetchone()
            if row is None or _is_external_content_fts(row["sql"]):
                conn.commit()
                return

            conn.execute("DROP TRIGGER IF EXISTS nodes_ai")
            conn.execute("DROP TRIGGER IF EXISTS nodes_ad")
            conn.execute("DROP TRIGGER IF EXISTS nodes_au")
            conn.execute("DROP TABLE IF EXISTS nodes_fts")
            conn.execute(_NODES_FTS_CREATE_SQL)
            for trigger_sql in _NODES_FTS_TRIGGERS_SQL:
                conn.execute(trigger_sql)
            conn.execute("INSERT INTO nodes_fts(nodes_fts) VALUES('rebuild')")
            conn.commit()

    def _migrate_nodes_ast_trigram(self) -> None:
        """Atomically create external-content FTS5 trigram index on existing databases."""
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            nodes_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'nodes'"
            ).fetchone()
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nodes_ast_trigram'"
            ).fetchone()
            if nodes_exists is None or (
                row is not None and _is_external_content_trigram_fts(row["sql"])
            ):
                conn.commit()
                return

            conn.execute("DROP TRIGGER IF EXISTS nodes_trigram_ai")
            conn.execute("DROP TRIGGER IF EXISTS nodes_trigram_ad")
            conn.execute("DROP TRIGGER IF EXISTS nodes_trigram_au")
            conn.execute("DROP TABLE IF EXISTS nodes_ast_trigram")
            conn.execute(_NODES_AST_TRIGRAM_CREATE_SQL)
            for trigger_sql in _NODES_AST_TRIGRAM_TRIGGERS_SQL:
                conn.execute(trigger_sql)
            conn.execute("INSERT INTO nodes_ast_trigram(nodes_ast_trigram) VALUES('rebuild')")
            conn.commit()

    @with_write_retry()
    def upsert_node(self, node: Node) -> None:
        """Insert or update a node; FTS5 search index is maintained via triggers."""
        clean_fp = _clean_path(node.file_path)
        qualified = node.qualified_name or node.name
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                _UPSERT_NODE_SQL,
                (
                    node.id,
                    node.name,
                    qualified,
                    node.parent_id,
                    node.kind,
                    clean_fp,
                    node.start_line,
                    node.end_line,
                    node.signature,
                    node.docstring,
                    json.dumps(node.decorators) if node.decorators else None,
                    node.visibility,
                    node.centrality,
                ),
            )
            conn.commit()

    @with_write_retry()
    def upsert_edge(self, edge: Edge) -> None:
        """Insert an edge."""
        sql = (
            "INSERT INTO edges (from_node_id, to_node_id, relation_type, call_line, confidence) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                sql,
                (
                    edge.from_node_id,
                    edge.to_node_id,
                    edge.relation_type,
                    edge.call_line,
                    getattr(edge, "confidence", "exact"),
                ),
            )
            conn.commit()

    @with_write_retry()
    def batch_save_file_index(
        self,
        file_path: str,
        content_hash: str,
        nodes: list[Node],
        edges: list[Edge],
        indexed_time: int | None = None,
        imported_symbols: dict[str, tuple[str, str]] | None = None,
        target_symbols: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        """Atomically clear old file data and persist new nodes, edges, FTS5, and hash."""
        file_path = _clean_path(file_path)
        self._resolve_vector_store()
        idx_time = indexed_time if indexed_time is not None else int(time.time())
        node_tuples = [
            (
                n.id,
                n.name,
                n.qualified_name or n.name,
                n.parent_id,
                n.kind,
                _clean_path(n.file_path),
                n.start_line,
                n.end_line,
                n.signature,
                n.docstring,
                json.dumps(n.decorators) if n.decorators else None,
                n.visibility,
                n.centrality,
            )
            for n in nodes
        ]
        edge_tuples = list(
            dict.fromkeys(
                (
                    e.from_node_id,
                    e.to_node_id,
                    e.relation_type,
                    e.call_line,
                    getattr(e, "confidence", "exact"),
                )
                for e in edges
            )
        )

        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Detect symbols deleted from this file to cleanly prune orphaned inbound edges
            old_node_ids = {
                r[0]
                for r in conn.execute(
                    "SELECT id FROM nodes WHERE file_path = ?", (file_path,)
                ).fetchall()
            }
            old_node_id_list = sorted(old_node_ids)
            new_node_ids = {n[0] for n in node_tuples}
            deleted_node_ids = old_node_ids - new_node_ids
            candidate_target_ids: set[str] = set()

            # 1. Clear previous edges, embeddings, doc links, taint contracts, and nodes
            if old_node_id_list:
                candidate_target_ids.update(_collect_outbound_targets(conn, old_node_id_list))
                for chunk in _iter_chunks(old_node_id_list):
                    placeholders = ",".join("?" for _ in chunk)
                    conn.execute(
                        f"DELETE FROM edges WHERE from_node_id IN ({placeholders})",
                        chunk,
                    )
                    conn.execute(
                        f"DELETE FROM node_embeddings WHERE node_id IN ({placeholders})",
                        chunk,
                    )
                    conn.execute(
                        f"DELETE FROM symbol_doc_links WHERE symbol_id IN ({placeholders})",
                        chunk,
                    )

            if deleted_node_ids:
                candidate_target_ids.update(deleted_node_ids)
                for chunk in _iter_chunks(sorted(deleted_node_ids)):
                    placeholders = ",".join("?" for _ in chunk)
                    conn.execute(
                        f"DELETE FROM edges WHERE to_node_id IN ({placeholders})",
                        chunk,
                    )

            _delete_taint_contracts(conn, [file_path], old_node_id_list)

            if old_node_id_list:
                conn.execute("DELETE FROM nodes WHERE file_path = ?", (file_path,))

            # 2. Batch insert nodes (FTS5 index maintained via triggers)
            if node_tuples:
                conn.executemany(_UPSERT_NODE_SQL, node_tuples)

            # 3. Batch insert edges
            if edge_tuples:
                conn.executemany(
                    """
                    INSERT INTO edges (
                        from_node_id, to_node_id, relation_type, call_line, confidence
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    edge_tuples,
                )

            # 3b. Persist cross-file import mappings for transitive re-export & heuristic linking
            conn.execute("DELETE FROM file_imports WHERE file_path = ?", (file_path,))
            if imported_symbols:
                import_tuples = [
                    (file_path, alias, _clean_path(tgt_f), tgt_sym)
                    for alias, (tgt_f, tgt_sym) in imported_symbols.items()
                    if tgt_f and tgt_f != "external"
                ]
                if import_tuples:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO file_imports (
                            file_path, local_alias, target_file, target_symbol
                        ) VALUES (?, ?, ?, ?)
                        """,
                        import_tuples,
                    )

            if target_symbols:
                target_tuples = [
                    (tid, _clean_path(t_file), t_sym)
                    for tid, (t_file, t_sym) in target_symbols.items()
                    if t_file and t_sym
                ]
                if target_tuples:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO edge_targets (
                            target_id, target_file, target_symbol
                        ) VALUES (?, ?, ?)
                        """,
                        target_tuples,
                    )

            # Prune only edge_targets whose referencing edges were deleted and not re-inserted
            if candidate_target_ids:
                new_edge_targets = {e[1] for e in edge_tuples if e[1] is not None}
                _prune_edge_targets(conn, candidate_target_ids - new_edge_targets)

            # 4. Update file hash tracking
            conn.execute(
                """
                INSERT OR REPLACE INTO indexed_files (file_path, content_hash, updated_at)
                VALUES (?, ?, ?)
                """,
                (file_path, content_hash, idx_time),
            )
            conn.commit()

        if self.vector_store and self.vector_store.is_available():
            try:
                self.vector_store.delete_file_embeddings(file_path)
            except Exception as e:
                logger.warning("Failed to delete old file embeddings for %s: %s", file_path, e)

    @with_write_retry()
    def clear_file(self, file_path: str) -> None:
        """Remove all nodes, edges (inbound & outbound), FTS5, and file metadata."""
        file_path = _clean_path(file_path)
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old_node_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM nodes WHERE file_path = ?", (file_path,)
                ).fetchall()
            ]
            candidate_target_ids: set[str] = set()
            if old_node_ids:
                candidate_target_ids.update(old_node_ids)
                candidate_target_ids.update(_collect_outbound_targets(conn, old_node_ids))
                for chunk in _iter_chunks(old_node_ids):
                    placeholders = ",".join("?" for _ in chunk)
                    conn.execute(
                        f"DELETE FROM edges WHERE from_node_id IN ({placeholders})",
                        chunk,
                    )
                    conn.execute(
                        f"DELETE FROM edges WHERE to_node_id IN ({placeholders})",
                        chunk,
                    )
                    conn.execute(
                        f"DELETE FROM node_embeddings WHERE node_id IN ({placeholders})",
                        chunk,
                    )
                    conn.execute(
                        f"DELETE FROM symbol_doc_links WHERE symbol_id IN ({placeholders})",
                        chunk,
                    )

            _delete_taint_contracts(conn, [file_path], old_node_ids)

            if old_node_ids:
                conn.execute("DELETE FROM nodes WHERE file_path = ?", (file_path,))

            conn.execute("DELETE FROM file_imports WHERE file_path = ?", (file_path,))
            if candidate_target_ids:
                _prune_edge_targets(conn, candidate_target_ids)
            conn.execute("DELETE FROM indexed_files WHERE file_path = ?", (file_path,))
            conn.commit()

        self._resolve_vector_store()
        if self.vector_store and self.vector_store.is_available():
            try:
                self.vector_store.delete_file_embeddings(file_path)
            except Exception as e:
                logger.warning("Failed to delete file embeddings for %s: %s", file_path, e)

    def get_all_indexed_file_paths(self) -> set[str]:
        """Retrieve all indexed file paths currently recorded in the database."""
        with self._get_conn() as conn:
            cursor = conn.execute("SELECT file_path FROM indexed_files")
            return {row[0] for row in cursor.fetchall()}

    def get_all_file_hashes(self) -> dict[str, str]:
        """Retrieve a mapping of all indexed file paths to their stored SHA-256 content hashes."""
        with self._get_conn() as conn:
            cursor = conn.execute("SELECT file_path, content_hash FROM indexed_files")
            return {
                row[0]: row[1]
                for row in cursor.fetchall()
                if row[0] is not None and row[1] is not None
            }

    @with_write_retry()
    def batch_save_workspace_index(
        self,
        file_records: list[
            tuple[
                str,
                str,
                list[Node],
                list[Edge],
                dict[str, tuple[str, str]] | None,
                dict[str, tuple[str, str]] | None,
            ]
        ],
        deleted_files: list[str] | None = None,
        indexed_time: int | None = None,
        fts_rebuild_threshold: int | None = None,
    ) -> int:
        """Atomically persist multiple extracted files and purge deleted files."""
        if not file_records and not deleted_files:
            return 0

        self._resolve_vector_store()
        idx_time = indexed_time if indexed_time is not None else int(time.time())
        threshold = (
            self.FTS_BULK_REBUILD_THRESHOLD
            if fts_rebuild_threshold is None
            else fts_rebuild_threshold
        )

        # Prepare all normalized tuples outside the write lock
        deleted_set = {_clean_path(del_path) for del_path in (deleted_files or [])}
        dirty_paths_set: set[str] = set()
        new_ids_by_file: dict[str, set[str]] = {}
        touched_paths_seen: dict[str, None] = dict.fromkeys(deleted_set)

        all_node_tuples: list[tuple[Any, ...]] = []
        all_edge_tuples: list[tuple[Any, ...]] = []
        all_import_tuples: list[tuple[str, str, str, str]] = []
        all_target_tuples: list[tuple[str, str, str]] = []
        all_hash_tuples: list[tuple[str, str, int]] = []

        for (
            raw_fp,
            content_hash,
            nodes,
            edges,
            imported_symbols,
            target_symbols,
        ) in file_records:
            fp = _clean_path(raw_fp)
            dirty_paths_set.add(fp)
            touched_paths_seen[fp] = None
            file_new_ids = new_ids_by_file.setdefault(fp, set())

            for n in nodes:
                file_new_ids.add(n.id)
                clean_n_fp = _clean_path(n.file_path)
                all_node_tuples.append(
                    (
                        n.id,
                        n.name,
                        n.qualified_name or n.name,
                        n.parent_id,
                        n.kind,
                        clean_n_fp,
                        n.start_line,
                        n.end_line,
                        n.signature,
                        n.docstring,
                        json.dumps(n.decorators) if n.decorators else None,
                        n.visibility,
                        n.centrality,
                    )
                )

            for e in edges:
                all_edge_tuples.append(
                    (
                        e.from_node_id,
                        e.to_node_id,
                        e.relation_type,
                        e.call_line,
                        getattr(e, "confidence", "exact"),
                    )
                )

            if imported_symbols:
                for alias, (tgt_f, tgt_sym) in imported_symbols.items():
                    if tgt_f and tgt_f != "external":
                        all_import_tuples.append((fp, alias, _clean_path(tgt_f), tgt_sym))

            if target_symbols:
                for tid, (t_file, t_sym) in target_symbols.items():
                    if t_file and t_sym:
                        all_target_tuples.append((tid, _clean_path(t_file), t_sym))

            all_hash_tuples.append((fp, content_hash, idx_time))

        touched_paths = list(touched_paths_seen)
        unique_edges = list(dict.fromkeys(all_edge_tuples)) if all_edge_tuples else []
        deleted_only_set = deleted_set - dirty_paths_set

        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")

            nodes_table_empty = conn.execute("SELECT 1 FROM nodes LIMIT 1").fetchone() is None
            indexed_files_empty = (
                conn.execute("SELECT 1 FROM indexed_files LIMIT 1").fetchone() is None
            )

            suspend_fts = len(all_node_tuples) >= threshold or (
                nodes_table_empty and len(all_node_tuples) > 0
            )

            existing_node_files: set[str] = set()
            existing_indexed_files: set[str] = set()
            old_ids_by_file: dict[str, set[str]] = {}
            candidate_target_ids: set[str] = set()

            # 1. Set-based cleanup for files that already exist in nodes or indexed_files
            if not (nodes_table_empty and indexed_files_empty):
                if not nodes_table_empty:
                    for chunk in _iter_chunks(touched_paths):
                        placeholders = ",".join("?" for _ in chunk)
                        rows = conn.execute(
                            f"SELECT file_path, id FROM nodes WHERE file_path IN ({placeholders})",
                            chunk,
                        ).fetchall()
                        for fp_row, nid in rows:
                            existing_node_files.add(fp_row)
                            old_ids_by_file.setdefault(fp_row, set()).add(nid)

                if not indexed_files_empty:
                    for chunk in _iter_chunks(touched_paths):
                        placeholders = ",".join("?" for _ in chunk)
                        rows = conn.execute(
                            "SELECT file_path FROM indexed_files "
                            f"WHERE file_path IN ({placeholders})",
                            chunk,
                        ).fetchall()
                        for row in rows:
                            existing_indexed_files.add(row[0])

                active_paths = sorted(existing_node_files | existing_indexed_files)
                active_deleted_only = [p for p in active_paths if p in deleted_only_set]

                all_old_node_ids_set: set[str] = set()
                all_removed_symbol_ids_set: set[str] = set()
                for fp_existing, old_ids in old_ids_by_file.items():
                    all_old_node_ids_set.update(old_ids)
                    if fp_existing in deleted_only_set:
                        all_removed_symbol_ids_set.update(old_ids)
                    else:
                        all_removed_symbol_ids_set.update(
                            old_ids - new_ids_by_file.get(fp_existing, set())
                        )

                all_old_node_ids = sorted(all_old_node_ids_set)
                all_removed_symbol_ids = sorted(all_removed_symbol_ids_set)

                if all_old_node_ids:
                    candidate_target_ids.update(_collect_outbound_targets(conn, all_old_node_ids))
                    for chunk in _iter_chunks(all_old_node_ids):
                        placeholders = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"DELETE FROM edges WHERE from_node_id IN ({placeholders})",
                            chunk,
                        )
                        conn.execute(
                            f"DELETE FROM node_embeddings WHERE node_id IN ({placeholders})",
                            chunk,
                        )
                        conn.execute(
                            f"DELETE FROM symbol_doc_links WHERE symbol_id IN ({placeholders})",
                            chunk,
                        )

                if all_removed_symbol_ids:
                    candidate_target_ids.update(all_removed_symbol_ids)
                    for chunk in _iter_chunks(all_removed_symbol_ids):
                        placeholders = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"DELETE FROM edges WHERE to_node_id IN ({placeholders})",
                            chunk,
                        )

                if active_paths or all_old_node_ids:
                    _delete_taint_contracts(conn, active_paths, all_old_node_ids)

                if active_paths:
                    for chunk in _iter_chunks(active_paths):
                        placeholders = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"DELETE FROM file_imports WHERE file_path IN ({placeholders})",
                            chunk,
                        )

                if active_deleted_only:
                    for chunk in _iter_chunks(active_deleted_only):
                        placeholders = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"DELETE FROM indexed_files WHERE file_path IN ({placeholders})",
                            chunk,
                        )

            # 2. Suspend row-level FTS5 triggers for bulk writes or cold DB loads
            if suspend_fts:
                _suspend_nodes_fts_triggers(conn)

            if existing_node_files:
                for chunk in _iter_chunks(sorted(existing_node_files)):
                    placeholders = ",".join("?" for _ in chunk)
                    conn.execute(
                        f"DELETE FROM nodes WHERE file_path IN ({placeholders})",
                        chunk,
                    )

            if all_node_tuples:
                conn.executemany(_UPSERT_NODE_SQL, all_node_tuples)

            if unique_edges:
                conn.executemany(
                    """
                    INSERT INTO edges (
                        from_node_id, to_node_id, relation_type, call_line, confidence
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    unique_edges,
                )

            if all_import_tuples:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO file_imports (
                        file_path, local_alias, target_file, target_symbol
                    ) VALUES (?, ?, ?, ?)
                    """,
                    all_import_tuples,
                )

            if all_target_tuples:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO edge_targets (
                        target_id, target_file, target_symbol
                    ) VALUES (?, ?, ?)
                    """,
                    all_target_tuples,
                )

            if candidate_target_ids:
                new_edge_targets = {e[1] for e in unique_edges if e[1] is not None}
                _prune_edge_targets(conn, candidate_target_ids - new_edge_targets)

            if all_hash_tuples:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO indexed_files (file_path, content_hash, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    all_hash_tuples,
                )

            if suspend_fts:
                _restore_nodes_fts_triggers(conn)

            conn.commit()

        if self.vector_store and self.vector_store.is_available() and touched_paths:
            try:
                if hasattr(self.vector_store, "delete_files_embeddings"):
                    self.vector_store.delete_files_embeddings(touched_paths)
                else:
                    for fp in touched_paths:
                        self.vector_store.delete_file_embeddings(fp)
            except Exception as e:
                logger.warning("Failed to delete old file embeddings in batch: %s", e)

        return len(file_records)

    def get_file_hash(self, file_path: str) -> str | None:
        """Retrieve stored content hash for a file."""
        file_path = _clean_path(file_path)
        with self._get_conn() as conn:
            cursor = conn.execute(
                "SELECT content_hash FROM indexed_files WHERE file_path = ?", (file_path,)
            )
            row = cursor.fetchone()
            return row[0] if row else None

    @with_write_retry()
    def update_file_hash(self, file_path: str, content_hash: str, updated_at: int) -> None:
        """Update or insert content hash for a file."""
        file_path = _clean_path(file_path)
        sql = (
            "INSERT OR REPLACE INTO indexed_files (file_path, content_hash, updated_at) "
            "VALUES (?, ?, ?)"
        )
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(sql, (file_path, content_hash, updated_at))
            conn.commit()

    def get_meta(self, key: str) -> str | None:
        """Retrieve a metadata value by key."""
        with self._get_conn() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else None

    @with_write_retry()
    def set_meta(self, key: str, value: str) -> None:
        """Upsert a metadata key-value pair."""
        sql = (
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP"
        )
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(sql, (key, value))
            conn.commit()

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        with self._get_conn() as conn:
            cursor = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_graph_data(
        self, file_path: str | None = None, *, include_docstring: bool = True
    ) -> dict[str, list[dict[str, Any]]]:
        """Return nodes and connected edges for visualization, optionally filtered by file."""
        clean_fp = _clean_path(file_path) if file_path else None
        cols = "*" if include_docstring else _GRAPH_NODE_COLUMNS_NO_DOCSTRING
        with self._get_conn() as conn:
            if clean_fp:
                prefix = clean_fp.rstrip("/")
                if prefix:
                    nodes_cursor = conn.execute(
                        f"SELECT {cols} FROM nodes "
                        "WHERE file_path = ? OR (file_path >= ? AND file_path < ?)",
                        (prefix, f"{prefix}/", f"{prefix}0"),
                    )
                else:
                    nodes_cursor = conn.execute(
                        f"SELECT {cols} FROM nodes "
                        "WHERE file_path = ? OR (file_path >= ? AND file_path < ?)",
                        (clean_fp, "/", "0"),
                    )
            else:
                nodes_cursor = conn.execute(f"SELECT {cols} FROM nodes")

            nodes = [dict(row) for row in nodes_cursor.fetchall()]
            if not nodes:
                return {"nodes": [], "edges": []}

            if clean_fp:
                node_ids = [n["id"] for n in nodes]
                edges_by_id: dict[int, dict[str, Any]] = {}
                for i in range(0, len(node_ids), _SQL_IN_CHUNK_SIZE):
                    chunk = node_ids[i : i + _SQL_IN_CHUNK_SIZE]
                    placeholders = ",".join("?" for _ in chunk)
                    for erow in conn.execute(
                        f"SELECT * FROM edges WHERE from_node_id IN ({placeholders})",
                        chunk,
                    ).fetchall():
                        edges_by_id[erow["id"]] = dict(erow)
                    for erow in conn.execute(
                        f"SELECT * FROM edges WHERE to_node_id IN ({placeholders})",
                        chunk,
                    ).fetchall():
                        edges_by_id[erow["id"]] = dict(erow)
                edges = [edges_by_id[eid] for eid in sorted(edges_by_id)]
            else:
                edges_cursor = conn.execute("SELECT * FROM edges")
                edges = [dict(row) for row in edges_cursor.fetchall()]

        return {"nodes": nodes, "edges": edges}

    @with_write_retry()
    def update_centrality_scores(
        self, use_pagerank: bool = False, damping: float = 0.85, max_iter: int = 20
    ) -> dict[str, float]:
        """Compute and persist graph centrality for nodes.

        Defaults to log-normalized in-degree centrality (`ROUND(LN(1.0 + COUNT(*)), 4)`).
        If `use_pagerank=True`, executes iterative power convergence PageRank with damping factor.
        """
        if not use_pagerank:
            sql = """
            WITH edge_counts AS (
                SELECT to_node_id, ROUND(LN(1.0 + COUNT(*)), 4) AS score
                FROM edges
                WHERE relation_type IN ('calls', 'references', 'inherits', 'implements', 'imports')
                GROUP BY to_node_id
            )
            UPDATE nodes
            SET centrality = COALESCE(edge_counts.score, 0.0)
            FROM nodes n
            LEFT JOIN edge_counts ON n.id = edge_counts.to_node_id
            WHERE nodes.id = n.id AND nodes.centrality != COALESCE(edge_counts.score, 0.0);
            """
            with self._get_conn() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(sql)
                conn.commit()
                cursor = conn.execute("SELECT id, centrality FROM nodes WHERE centrality > 0")
                return {str(row[0]): float(row[1]) for row in cursor.fetchall()}

        return self._compute_and_save_pagerank(damping=damping, max_iter=max_iter)

    def _compute_and_save_pagerank(
        self, damping: float = 0.85, max_iter: int = 20
    ) -> dict[str, float]:
        """Iterative PageRank calculation over the directed symbol call graph."""
        with self._get_conn() as conn:
            # 1. Fetch all node IDs
            cur = conn.execute("SELECT id FROM nodes")
            node_ids = [str(r[0]) for r in cur.fetchall()]
            n = len(node_ids)
            if n == 0:
                return {}

            # 2. Fetch outgoing edges and build adjacency + out-degree
            rel_types = "('calls', 'references', 'inherits', 'implements', 'imports')"
            cur = conn.execute(
                f"SELECT from_node_id, to_node_id FROM edges WHERE relation_type IN {rel_types}"
            )
            out_degrees: dict[str, int] = {}
            incoming: dict[str, list[str]] = {nid: [] for nid in node_ids}
            for u, v in cur.fetchall():
                out_degrees[u] = out_degrees.get(u, 0) + 1
                if v in incoming:
                    incoming[v].append(u)

            # 3. Iterative power method
            ranks = dict.fromkeys(node_ids, 1.0 / n)
            base_score = (1.0 - damping) / n

            for _ in range(max_iter):
                new_ranks: dict[str, float] = {}
                for nid in node_ids:
                    in_sum = sum(
                        ranks[u] / out_degrees[u]
                        for u in incoming[nid]
                        if out_degrees.get(u, 0) > 0
                    )
                    new_ranks[nid] = base_score + damping * in_sum
                ranks = new_ranks

            # Normalize to log scale for consistent downstream hybrid search weighting
            normalized_scores = {
                nid: round(float(math.log(1.0 + r * n * 10.0)), 4) for nid, r in ranks.items()
            }

            # 4. Batch update SQLite
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany(
                "UPDATE nodes SET centrality = ? WHERE id = ?",
                [(score, nid) for nid, score in normalized_scores.items()],
            )
            conn.commit()
            return normalized_scores

    def get_nodes_by_ids(self, node_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Fetch full node dictionaries keyed by node ID with parameter chunking."""
        if not node_ids:
            return {}
        result: dict[str, dict[str, Any]] = {}
        chunk_size = 500
        with self._get_conn() as conn:
            for i in range(0, len(node_ids), chunk_size):
                chunk = node_ids[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                cursor = conn.execute(
                    f"SELECT * FROM nodes WHERE id IN ({placeholders})", tuple(chunk)
                )
                for row in cursor.fetchall():
                    result[row["id"]] = dict(row)
        return result

    @with_write_retry()
    def prune_orphaned_edges(self) -> int:
        """Prunes exact edges whose target node no longer exists and legacy builtin edges."""
        from vibetrace.indexer.parsers.builtins import GO_BUILTINS

        builtin_targets = tuple(f"unresolved:{name}" for name in sorted(GO_BUILTINS))
        ph = ",".join("?" for _ in builtin_targets)
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                f"""
                DELETE FROM edges
                WHERE (
                    confidence = 'exact'
                    AND to_node_id NOT LIKE 'unresolved:%'
                    AND to_node_id NOT IN (SELECT id FROM nodes)
                ) OR to_node_id IN ({ph})
                """,
                builtin_targets,
            )
            deleted = cursor.rowcount
            if deleted > 0:
                conn.execute(
                    "DELETE FROM edge_targets "
                    "WHERE target_id NOT IN (SELECT DISTINCT to_node_id FROM edges)"
                )
                conn.commit()
            return max(0, deleted)

    @with_write_retry()
    def purge_orphaned_embeddings(self) -> int:
        """Purge vector embeddings whose referenced node_id no longer exists in nodes table."""
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """
                DELETE FROM node_embeddings
                WHERE node_id NOT IN (SELECT id FROM nodes)
                """
            )
            deleted = max(0, cursor.rowcount)
            conn.commit()
            valid_ids = {str(r[0]) for r in conn.execute("SELECT id FROM nodes").fetchall()}

        self._resolve_vector_store()
        if self.vector_store and self.vector_store.is_available():
            try:
                if hasattr(self.vector_store, "purge_orphaned_embeddings"):
                    deleted += int(self.vector_store.purge_orphaned_embeddings(valid_ids))
            except Exception as e:
                logger.warning("Failed to purge orphaned LanceDB embeddings: %s", e)

        return deleted
