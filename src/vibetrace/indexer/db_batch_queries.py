"""Chunked batched query mixin for IndexerDB graph traversals."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

_BATCH_CHUNK_SIZE = 500


class DBBatchQueriesMixin:
    """Mixin providing chunked batched neighbor and dependent queries for IndexerDB."""

    def _get_conn(self) -> Any:
        raise NotImplementedError

    def connection_scope(self) -> Any:
        raise NotImplementedError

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

    def get_nodes_in_files_batch(
        self, file_paths: Iterable[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Get all nodes for multiple files in chunked SQL queries, ordered by line and name."""
        from vibetrace.indexer.db_queries import _clean_path

        unique_paths = list(dict.fromkeys(_clean_path(fp) for fp in file_paths))
        if not unique_paths:
            return {}

        result: dict[str, list[dict[str, Any]]] = {fp: [] for fp in unique_paths}

        with self._get_conn() as conn:
            for i in range(0, len(unique_paths), _BATCH_CHUNK_SIZE):
                chunk = unique_paths[i : i + _BATCH_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                query = (
                    "SELECT id, name, qualified_name, kind, file_path, "
                    "start_line, end_line, signature, docstring FROM nodes "
                    f"WHERE file_path IN ({placeholders}) "
                    "ORDER BY file_path ASC, start_line ASC, name ASC"
                )
                cursor = conn.execute(query, tuple(chunk))
                for row in cursor.fetchall():
                    row_dict = dict(row)
                    result[row_dict["file_path"]].append(row_dict)

        return result
