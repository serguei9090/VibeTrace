"""AST, lexical, and recursive CTE query operations for IndexerDB."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Iterable
from typing import Any, Literal

from vibetrace.indexer.db_retry import with_write_retry

logger = logging.getLogger(__name__)

_BATCH_CHUNK_SIZE = 500


def _clean_path(path: str) -> str:
    """Normalize Windows backslashes and strip leading redundant './' prefixes."""
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


class DBQueriesMixin:
    """Mixin providing AST, FTS5 BM25 lexical search, and recursive CTE pathfinding."""

    def _get_conn(self) -> Any:
        raise NotImplementedError

    def connection_scope(self) -> Any:
        raise NotImplementedError

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_nodes_by_ids(self, node_ids: list[str]) -> dict[str, dict[str, Any]]:
        raise NotImplementedError

    @with_write_retry()
    def link_cross_file_edges(self) -> int:
        """Resolves transitive re-exports and 2-level fallback edges across indexed files."""
        with self._get_conn() as conn:
            unresolved = conn.execute(
                """
                SELECT e.id, e.from_node_id, e.to_node_id, n.file_path AS caller_file,
                       et.target_file, et.target_symbol
                FROM edges e
                JOIN nodes n ON e.from_node_id = n.id
                LEFT JOIN nodes tgt ON e.to_node_id = tgt.id
                LEFT JOIN edge_targets et ON e.to_node_id = et.target_id
                WHERE tgt.id IS NULL
                  AND e.relation_type IN ('calls', 'references', 'inherits')
                """
            ).fetchall()
            if not unresolved:
                return 0

            # Build in-memory lookup maps for fast single-pass linking
            imports_map: dict[tuple[str, str], tuple[str, str]] = {}
            imported_files_by_caller: dict[str, set[str]] = {}
            for r in conn.execute(
                "SELECT file_path, local_alias, target_file, target_symbol FROM file_imports"
            ).fetchall():
                imports_map[(r["file_path"], r["local_alias"])] = (
                    r["target_file"],
                    r["target_symbol"],
                )
                imported_files_by_caller.setdefault(r["file_path"], set()).add(r["target_file"])

            nodes_by_file_qual: dict[tuple[str, str], str] = {}
            nodes_by_qual: dict[str, list[tuple[str, str]]] = {}
            nodes_by_name: dict[str, list[tuple[str, str]]] = {}
            for r in conn.execute(
                "SELECT id, name, qualified_name, file_path FROM nodes WHERE kind != 'module'"
            ).fetchall():
                fp, qn, nm, nid = r["file_path"], r["qualified_name"], r["name"], r["id"]
                nodes_by_file_qual[(fp, qn)] = nid
                if qn == nm or (fp, nm) not in nodes_by_file_qual:
                    nodes_by_file_qual[(fp, nm)] = nid
                nodes_by_qual.setdefault(qn, []).append((fp, nid))
                nodes_by_name.setdefault(nm, []).append((fp, nid))

            def _match_candidates(
                cands: list[tuple[str, str]], caller_imps: set[str], imp_conf: str
            ) -> tuple[str, str] | None:
                if not cands:
                    return None
                imp_hits = [nid for fp, nid in cands if fp in caller_imps]
                if len(imp_hits) == 1:
                    return imp_hits[0], imp_conf
                if len(cands) == 1:
                    return cands[0][1], "inferred"
                return None

            updates: list[tuple[str, str, int]] = []
            for row in unresolved:
                edge_id = row["id"]
                caller_file = row["caller_file"]
                t_file = row["target_file"] or caller_file
                t_sym = row["target_symbol"] or ""
                if not t_sym:
                    continue

                # Level 1: Follow transitive re-exports in `file_imports` (up to 4 hops)
                cur_file, cur_sym = t_file, t_sym
                resolved_exact_id: str | None = None
                for _ in range(4):
                    prefix = cur_sym.split(".", 1)[0]
                    rest = cur_sym.split(".", 1)[1] if "." in cur_sym else ""
                    imp = imports_map.get((cur_file, cur_sym)) or imports_map.get(
                        (cur_file, prefix)
                    )
                    if not imp:
                        break
                    next_file, next_sym = imp
                    if next_sym == "__module__":
                        cur_file = next_file
                        cur_sym = rest if rest else prefix
                    else:
                        cur_file = next_file
                        cur_sym = f"{next_sym}.{rest}" if rest else next_sym
                    cand_id = nodes_by_file_qual.get((cur_file, cur_sym))
                    if cand_id:
                        resolved_exact_id = cand_id
                        break

                if resolved_exact_id:
                    updates.append((resolved_exact_id, "exact", edge_id))
                    continue

                caller_imps = imported_files_by_caller.get(caller_file, set())
                probe_list: list[tuple[list[tuple[str, str]], str]] = []
                if "." in t_sym:
                    probe_list.append((nodes_by_qual.get(t_sym, []), "exact"))
                if t_sym.endswith(".new"):
                    cls_q = t_sym[:-4]
                    probe_list.extend(
                        [
                            (nodes_by_qual.get(f"{cls_q}.initialize", []), "exact"),
                            (nodes_by_qual.get(cls_q, []), "exact"),
                            (nodes_by_name.get(cls_q.split(".")[-1], []), "exact"),
                        ]
                    )
                probe_list.append((nodes_by_name.get(t_sym.split(".")[-1], []), "inferred"))
                for cands, imp_conf in probe_list:
                    if hit := _match_candidates(cands, caller_imps, imp_conf):
                        updates.append((hit[0], hit[1], edge_id))
                        break

            if updates:
                conn.executemany(
                    "UPDATE edges SET to_node_id = ?, confidence = ? WHERE id = ?",
                    updates,
                )
                conn.commit()
            return len(updates)

    def get_edge_resolution_metrics(self) -> dict[str, Any]:
        """Compute resolution metrics across internal edges in the database."""
        with self._get_conn() as conn:
            rows = conn.execute(
                """
                SELECT e.id, e.from_node_id, e.to_node_id, e.confidence, e.relation_type,
                       n.file_path AS caller_file, et.target_file, et.target_symbol,
                       tgt.id AS resolved_target_id, tgt.name AS resolved_target_name
                FROM edges e
                JOIN nodes n ON e.from_node_id = n.id
                LEFT JOIN nodes tgt ON e.to_node_id = tgt.id
                LEFT JOIN edge_targets et ON e.to_node_id = et.target_id
                WHERE e.relation_type IN ('calls', 'references')
                """
            ).fetchall()

            total_internal = resolved_ast_exact = resolved_ast_inferred = resolved_lsp = 0
            unresolved_items: list[dict[str, Any]] = []

            for r in rows:
                if (r["target_file"] or "") == "external":
                    continue
                total_internal += 1
                if r["resolved_target_id"] is not None:
                    conf = r["confidence"] or "exact"
                    if conf == "lsp":
                        resolved_lsp += 1
                    elif conf == "inferred":
                        resolved_ast_inferred += 1
                    else:
                        resolved_ast_exact += 1
                else:
                    unresolved_items.append(
                        {
                            "edge_id": r["id"],
                            "from_node_id": r["from_node_id"],
                            "caller_file": r["caller_file"],
                            "target_symbol": r["target_symbol"] or r["to_node_id"],
                        }
                    )

            resolved_total = resolved_ast_exact + resolved_ast_inferred + resolved_lsp
            pct = round(resolved_total * 100.0 / total_internal, 2) if total_internal else 100.0
            return {
                "total_internal_call_edges": total_internal,
                "resolved_total": resolved_total,
                "resolved_ast_exact": resolved_ast_exact,
                "resolved_ast_inferred": resolved_ast_inferred,
                "resolved_lsp": resolved_lsp,
                "unresolved_internal_count": len(unresolved_items),
                "unresolved_internal_edges": unresolved_items,
                "resolution_percentage": pct,
            }

    def search_lexical(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search nodes using SQLite FTS5 BM25 ranking."""
        tokens = re.findall(r"\w+", query)
        if not tokens:
            return []

        sql = """
            SELECT n.id, n.name, n.qualified_name, n.kind, n.file_path,
                   n.start_line, n.end_line, n.signature, n.docstring, n.centrality,
                   bm25(nodes_fts) as rank
            FROM nodes_fts f
            JOIN nodes n ON f.rowid = n.rowid
            WHERE nodes_fts MATCH ?
            ORDER BY rank
            LIMIT ?
        """
        with self._get_conn() as conn:
            and_expr = " AND ".join(f'"{t}"*' for t in tokens)
            or_expr = " OR ".join(f'"{t}"*' for t in tokens)
            results: list[dict[str, Any]] = []
            seen_ids: set[str] = set()

            for expr in (and_expr, or_expr):
                try:
                    cursor = conn.execute(sql, (expr, limit))
                    for row in cursor.fetchall():
                        r_dict = dict(row)
                        if r_dict["id"] not in seen_ids:
                            seen_ids.add(r_dict["id"])
                            results.append(r_dict)
                            if len(results) >= limit:
                                return results
                except sqlite3.OperationalError as e:
                    logger.debug("FTS search syntax or operational error for expr %s: %s", expr, e)
                    continue
            return results

    def search_by_signature_pattern(
        self, pattern: str, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        """Search functions matching SQL LIKE pattern in signature, ranked by centrality."""
        p = pattern if "%" in pattern else f"%{pattern}%"
        with self._get_conn() as conn:
            query = (
                "SELECT id, name, qualified_name, kind, signature, file_path, "
                "start_line, end_line, centrality "
                "FROM nodes WHERE signature IS NOT NULL "
                "AND (signature LIKE ? OR (qualified_name || signature) LIKE ?) "
                "ORDER BY centrality DESC, file_path ASC, start_line ASC LIMIT ? OFFSET ?"
            )
            cursor = conn.execute(query, (p, p, limit, offset))
            return [dict(r) for r in cursor.fetchall()]

    def search_ast_exact_or_prefix(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search AST symbols ordered by exact match, prefix match, and substring match."""
        q = query.strip().removesuffix("()").strip()
        if not q:
            return []
        with self._get_conn() as conn:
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
            cursor = conn.execute(sql, (q, q, prefix, prefix, sub, sub, sub, limit))
            return [dict(r) for r in cursor.fetchall()]

    def find_path_recursive_cte(
        self,
        start_id: str,
        target_id: str,
        max_depth: int = 6,
        allowed_relations: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]] | None:
        """Find shortest execution path using native SQLite recursive CTE query."""
        if start_id == target_id:
            node = self.get_node(start_id)
            return [node] if node else None

        # Orphan protection: verify start and target exist in nodes table
        if not self.get_node(start_id) or not self.get_node(target_id):
            return None

        rel_filter = ""
        params: list[Any] = [start_id, start_id]
        if allowed_relations:
            placeholders = ",".join("?" for _ in allowed_relations)
            rel_filter = f" AND e.relation_type IN ({placeholders})"

        sql = f"""
        WITH RECURSIVE path_cte(current_id, depth, path_str) AS (
            SELECT ? AS current_id, 0 AS depth, ? AS path_str
            UNION ALL
            SELECT e.to_node_id, p.depth + 1,
                   p.path_str || char(31) || e.to_node_id
            FROM edges e
            JOIN path_cte p ON e.from_node_id = p.current_id
            JOIN nodes n ON e.to_node_id = n.id
            WHERE p.depth < ?
              AND instr(
                  char(31) || p.path_str || char(31),
                  char(31) || e.to_node_id || char(31)
              ) = 0{rel_filter}
        )
        SELECT path_str FROM path_cte
        WHERE current_id = ?
        ORDER BY depth ASC
        LIMIT 1
        """
        params.append(max_depth)
        if allowed_relations:
            params.extend(allowed_relations)
        params.append(target_id)

        with self._get_conn() as conn:
            cursor = conn.execute(sql, tuple(params))
            row = cursor.fetchone()
            if not row:
                return None
            path_ids = str(row[0]).split("\x1f")
            nodes_by_id = self.get_nodes_by_ids(path_ids)
            if len(nodes_by_id) != len(path_ids):
                return None
            return [nodes_by_id[nid] for nid in path_ids]

    def get_file_structure(
        self, file_path: str, limit: int = 100, offset: int = 0
    ) -> tuple[int, list[dict[str, Any]]]:
        """Return total count and paginated list of symbols in a file."""
        norm_path = _clean_path(file_path)
        with self._get_conn() as conn:
            count_cursor = conn.execute(
                "SELECT COUNT(*) FROM nodes WHERE file_path = ?", (norm_path,)
            )
            total = count_cursor.fetchone()[0]

            cursor = conn.execute(
                """SELECT id, name, qualified_name, parent_id, kind, signature,
                          start_line, end_line, decorators, visibility 
                   FROM nodes 
                   WHERE file_path = ? 
                   ORDER BY start_line
                   LIMIT ? OFFSET ?""",
                (norm_path, limit, offset),
            )
            rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            raw_dec = r.get("decorators")
            if raw_dec and isinstance(raw_dec, str):
                try:
                    r["decorators"] = json.loads(raw_dec)
                except (json.JSONDecodeError, ValueError) as e:
                    logger.warning("Malformed decorators JSON for node %s: %s", r.get("id"), e)
                    r["decorators"] = []
            elif not raw_dec:
                r["decorators"] = []
        return total, rows

    def find_nodes_by_name(self, name: str, file_path: str | None = None) -> list[dict[str, Any]]:
        """Find nodes matching name or qualified_name, optionally scoped to a file."""
        with self._get_conn() as conn:
            query = (
                "SELECT id, name, qualified_name, parent_id, file_path, kind, "
                "start_line, end_line, signature, docstring "
                "FROM nodes WHERE (name = ? OR qualified_name = ?)"
            )
            params: list[Any] = [name, name]
            if file_path:
                query += " AND file_path = ?"
                params.append(_clean_path(file_path))
            query += " ORDER BY file_path ASC, start_line ASC"
            cursor = conn.execute(query, tuple(params))
            return [dict(r) for r in cursor.fetchall()]

    def get_neighbors(
        self,
        node_id: str,
        direction: Literal["up", "down"],
        relation_types: tuple[str, ...] | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Get callers (up) or callees (down) for a node, optionally filtered by relation types."""
        with self._get_conn() as conn:
            filter_clause = ""
            params: list[Any] = [node_id]
            if relation_types:
                placeholders = ",".join("?" for _ in relation_types)
                filter_clause = f"AND e.relation_type IN ({placeholders})"
                params.extend(relation_types)

            join_col, where_col = (
                ("from_node_id", "to_node_id")
                if direction == "up"
                else ("to_node_id", "from_node_id")
            )
            query = f"""
                SELECT e.{join_col} as neighbor_id, e.relation_type, e.call_line,
                       n.name, n.qualified_name, n.file_path, n.kind,
                       n.start_line, n.end_line, n.signature
                FROM edges e
                JOIN nodes n ON e.{join_col} = n.id
                WHERE e.{where_col} = ? {filter_clause}
                ORDER BY n.file_path ASC, n.start_line ASC, n.name ASC
            """
            cursor = conn.execute(query, tuple(params))
            return [dict(r) for r in cursor.fetchall()]

    def get_neighbors_batch(
        self,
        node_ids: Iterable[str],
        direction: Literal["up", "down"],
        relation_types: tuple[str, ...] | list[str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Get callers (up) or callees (down) for multiple nodes in chunked SQL queries."""
        unique_ids = list(dict.fromkeys(node_ids))
        if not unique_ids:
            return {}

        result: dict[str, list[dict[str, Any]]] = {nid: [] for nid in unique_ids}
        rel_list = list(dict.fromkeys(relation_types)) if relation_types else []
        filter_clause = ""
        if rel_list:
            rel_placeholders = ",".join("?" for _ in rel_list)
            filter_clause = f"AND e.relation_type IN ({rel_placeholders})"

        join_col, where_col = (
            ("from_node_id", "to_node_id") if direction == "up" else ("to_node_id", "from_node_id")
        )
        chunk_size = min(_BATCH_CHUNK_SIZE, max(1, 900 - len(rel_list)))

        with self._get_conn() as conn:
            for i in range(0, len(unique_ids), chunk_size):
                chunk = unique_ids[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                query = f"""
                    SELECT e.{where_col} as source_id,
                           e.{join_col} as neighbor_id, e.relation_type, e.call_line,
                           n.name, n.qualified_name, n.file_path, n.kind,
                           n.start_line, n.end_line, n.signature
                    FROM edges e
                    JOIN nodes n ON e.{join_col} = n.id
                    WHERE e.{where_col} IN ({placeholders}) {filter_clause}
                    ORDER BY n.file_path ASC, n.start_line ASC, n.name ASC
                """
                params: list[Any] = [*chunk, *rel_list]
                cursor = conn.execute(query, tuple(params))
                for row in cursor.fetchall():
                    row_dict = dict(row)
                    src_id = row_dict.pop("source_id")
                    result[src_id].append(row_dict)

        return result

    def get_nodes_in_file(self, file_path: str) -> list[dict[str, Any]]:
        """Get all nodes in a file ordered by line number."""
        norm_path = _clean_path(file_path)
        with self._get_conn() as conn:
            query = (
                "SELECT id, name, qualified_name, kind, file_path, "
                "start_line, end_line, signature, docstring FROM nodes "
                "WHERE file_path = ? ORDER BY start_line ASC, name ASC"
            )
            cursor = conn.execute(query, (norm_path,))
            return [dict(r) for r in cursor.fetchall()]

    def get_incoming_dependents(self, node_id: str) -> list[dict[str, Any]]:
        """Find all incoming dependencies pointing to a node."""
        with self._get_conn() as conn:
            query = """
                SELECT DISTINCT n.id, n.name, n.qualified_name, n.file_path, n.kind, e.relation_type
                FROM edges e
                JOIN nodes n ON e.from_node_id = n.id
                WHERE e.to_node_id = ?
                ORDER BY n.file_path ASC, n.name ASC, e.relation_type ASC
            """
            cursor = conn.execute(query, (node_id,))
            return [dict(r) for r in cursor.fetchall()]

    def get_incoming_dependents_batch(
        self, node_ids: Iterable[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Find all incoming dependencies pointing to a batch of nodes in chunked SQL queries."""
        unique_ids = list(dict.fromkeys(node_ids))
        if not unique_ids:
            return {}

        result: dict[str, list[dict[str, Any]]] = {nid: [] for nid in unique_ids}

        with self._get_conn() as conn:
            for i in range(0, len(unique_ids), _BATCH_CHUNK_SIZE):
                chunk = unique_ids[i : i + _BATCH_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                query = f"""
                    SELECT DISTINCT e.to_node_id as target_id,
                                    n.id, n.name, n.qualified_name,
                                    n.file_path, n.kind, e.relation_type
                    FROM edges e
                    JOIN nodes n ON e.from_node_id = n.id
                    WHERE e.to_node_id IN ({placeholders})
                    ORDER BY n.file_path ASC, n.name ASC, e.relation_type ASC
                """
                cursor = conn.execute(query, tuple(chunk))
                for row in cursor.fetchall():
                    row_dict = dict(row)
                    target_id = row_dict.pop("target_id")
                    result[target_id].append(row_dict)

        return result

    def get_symbol_references(self, node_id: str) -> list[dict[str, Any]]:
        """Find calls, references, inheritance, implementations, or routes incoming to a node."""
        with self._get_conn() as conn:
            query = """
                SELECT n.name, n.qualified_name, n.file_path, n.start_line,
                       e.relation_type, e.call_line
                FROM edges e
                JOIN nodes n ON e.from_node_id = n.id
                WHERE e.to_node_id = ?
                  AND e.relation_type IN ('calls', 'references', 'inherits', 'implements', 'routes')
                ORDER BY n.file_path ASC, e.call_line ASC, n.name ASC
            """
            cursor = conn.execute(query, (node_id,))
            return [dict(r) for r in cursor.fetchall()]

    def get_file_imports(self, file_path: str) -> list[dict[str, Any]]:
        """Find all imported modules and symbols from a file."""
        norm_path = _clean_path(file_path)
        with self._get_conn() as conn:
            query = """
                SELECT DISTINCT n_to.name, n_to.file_path, n_to.kind
                FROM nodes n_from
                JOIN edges e ON n_from.id = e.from_node_id
                JOIN nodes n_to ON e.to_node_id = n_to.id
                WHERE n_from.file_path = ? AND e.relation_type = 'imports'
                ORDER BY n_to.file_path ASC, n_to.name ASC
            """
            cursor = conn.execute(query, (norm_path,))
            return [dict(r) for r in cursor.fetchall()]

    def get_file_dependents(self, file_path: str) -> list[dict[str, Any]]:
        """Find all project files and symbols that import from the given file."""
        norm_path = _clean_path(file_path)
        with self._get_conn() as conn:
            query = """
                SELECT DISTINCT n_from.file_path as dependent_file,
                                n_from.name as dependent_name,
                                n_to.name as imported_symbol
                FROM nodes n_to
                JOIN edges e ON n_to.id = e.to_node_id
                JOIN nodes n_from ON e.from_node_id = n_from.id
                WHERE n_to.file_path = ? AND e.relation_type = 'imports' AND n_from.file_path != ?
                UNION
                SELECT DISTINCT fi.file_path as dependent_file,
                                fi.local_alias as dependent_name,
                                fi.target_symbol as imported_symbol
                FROM file_imports fi
                WHERE fi.target_file = ? AND fi.file_path != ?
                ORDER BY dependent_file ASC, dependent_name ASC
            """
            cursor = conn.execute(query, (norm_path, norm_path, norm_path, norm_path))
            return [dict(r) for r in cursor.fetchall()]

    @with_write_retry()
    def upsert_embeddings(self, rows: list[tuple[str, bytes, int, str]]) -> None:
        """Batch insert or replace serialized float32 vector embeddings."""
        if not rows:
            return
        sql = (
            "INSERT OR REPLACE INTO node_embeddings (node_id, embedding, dimensions, model_id) "
            "VALUES (?, ?, ?, ?)"
        )
        with self._get_conn() as conn:
            conn.executemany(sql, rows)
            conn.commit()

    def get_all_embeddings(self, model_id: str | None = None) -> list[tuple[str, bytes, int]]:
        """Retrieve all stored node embeddings."""
        with self._get_conn() as conn:
            if model_id:
                cursor = conn.execute(
                    "SELECT node_id, embedding, dimensions FROM node_embeddings WHERE model_id = ?",
                    (model_id,),
                )
            else:
                cursor = conn.execute("SELECT node_id, embedding, dimensions FROM node_embeddings")
            return [(row[0], bytes(row[1]), int(row[2])) for row in cursor.fetchall()]

    def get_nodes_missing_embeddings(
        self, model_id: str, dimensions: int | None = None
    ) -> list[dict[str, Any]]:
        """Return nodes that do not yet have embeddings for the specified model and dimension."""
        dim_clause = "  AND e.dimensions = ?" if dimensions is not None else ""
        params: tuple[Any, ...] = (model_id, dimensions) if dimensions is not None else (model_id,)
        sql = (
            "SELECT n.* FROM nodes n "
            "LEFT JOIN node_embeddings e ON n.id = e.node_id "
            f"  AND e.model_id = ?{dim_clause} "
            "WHERE e.node_id IS NULL "
            "ORDER BY n.file_path ASC, n.start_line ASC, n.id ASC"
        )
        with self._get_conn() as conn:
            cursor = conn.execute(sql, params)
            return [dict(r) for r in cursor.fetchall()]

    def get_uncalled_private_functions(self, include_tests: bool = False) -> list[dict[str, Any]]:
        """Finds private/internal functions and methods with zero incoming calls or references."""
        test_filter = (
            ""
            if include_tests
            else """
              AND n.file_path NOT LIKE '%tests/%'
              AND n.file_path NOT LIKE '%test_%'
        """
        )
        sql = f"""
            SELECT n.id, n.name, n.qualified_name, n.kind, n.file_path,
                   n.start_line, n.end_line, n.signature, n.decorators
            FROM nodes n
            WHERE n.kind IN ('function', 'method')
              AND (
                  (substr(n.name, 1, 1) = '_' AND substr(n.name, 1, 2) != '__')
                  OR n.visibility = 'private'
              )
              {test_filter}
              AND (n.decorators IS NULL OR n.decorators NOT LIKE '%abstractmethod%')
              AND NOT EXISTS (
                  SELECT 1 FROM nodes p
                  WHERE p.id = n.parent_id AND p.kind IN ('function', 'method')
              )
              AND NOT EXISTS (
                  SELECT 1 FROM edges e
                  WHERE e.to_node_id = n.id
                    AND e.relation_type IN ('calls', 'references', 'routes')
              )
            ORDER BY n.file_path ASC, n.start_line ASC
        """
        with self._get_conn() as conn:
            cursor = conn.execute(sql)
            return [dict(r) for r in cursor.fetchall()]

    def get_statistics(self) -> dict[str, int]:
        """Returns total counts for nodes, edges, and indexed files in the graph."""
        with self._get_conn() as conn:
            node_c = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
            edge_c = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            file_c = conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]
            return {
                "nodes": int(node_c or 0),
                "edges": int(edge_c or 0),
                "files": int(file_c or 0),
            }
