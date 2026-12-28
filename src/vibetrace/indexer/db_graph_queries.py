"""Bounded graph slice, summary, and package aggregation queries for IndexerDB."""

from __future__ import annotations

import sqlite3
from typing import Any

# Column projection for bulk/slice graph responses (intentionally omits docstring).
_GRAPH_NODE_COLUMNS_NO_DOCSTRING = (
    "id, name, qualified_name, parent_id, kind, file_path, "
    "start_line, end_line, signature, decorators, visibility, centrality"
)

_GRAPH_SUMMARY_NODE_COLUMNS = (
    "id, name, qualified_name, kind, file_path, start_line, end_line, visibility"
)

_PRIMARY_ROOT_NAMES = ("main", "cli", "run", "app", "serve", "handler")
_SQL_IN_CHUNK_SIZE = 400


def _non_anonymous_sql(alias: str) -> str:
    """SQL predicate matching frontend isAnonymousSymbol(node) == false."""
    return (
        f"INSTR({alias}.name, '<anonymous') != 1 "
        f"AND INSTR(COALESCE({alias}.qualified_name, ''), '<anonymous') = 0 "
        f"AND INSTR({alias}.name, '<lambda>') = 0 "
        f"AND INSTR(COALESCE({alias}.qualified_name, ''), '<lambda>') = 0"
    )


def _normalize_dir_path(file_path: str) -> str:
    """Match frontend normalizeDirPath in packageGraph.ts."""
    norm = (file_path or "").replace("\\", "/")
    parts = norm.split("/")
    if len(parts) > 1:
        return "/".join(parts[:-1])
    return "root"


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


class DBGraphQueriesMixin:
    """Mixin providing O(visible) bounded graph slices, counts, summaries, and package views."""

    def _get_conn(self) -> Any:
        raise NotImplementedError

    def get_graph_counts(self) -> tuple[int, int]:
        """Return total (nodes, edges) counts in the database."""
        with self._get_conn() as conn:
            total_nodes = int(conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
            total_edges = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
        return total_nodes, total_edges

    def _query_neighbor_counts(
        self,
        conn: sqlite3.Connection,
        node_ids: list[str],
        *,
        show_anonymous: bool = False,
        visible_ids: set[str] | None = None,
    ) -> dict[str, dict[str, int]]:
        """Compute total and unrevealed caller/callee counts for a bounded set of nodes."""
        unique_ids = _dedupe_preserve_order(node_ids)
        counts: dict[str, dict[str, int]] = {
            nid: {
                "total_callers": 0,
                "total_callees": 0,
                "unrevealed_callers": 0,
                "unrevealed_callees": 0,
            }
            for nid in unique_ids
        }
        if not unique_ids:
            return counts

        anon_t = "" if show_anonymous else f" AND {_non_anonymous_sql('t')}"
        anon_s = "" if show_anonymous else f" AND {_non_anonymous_sql('s')}"
        vis = visible_ids if visible_ids is not None else set(unique_ids)
        vis_list = sorted(vis)

        for i in range(0, len(unique_ids), _SQL_IN_CHUNK_SIZE):
            chunk = unique_ids[i : i + _SQL_IN_CHUNK_SIZE]
            placeholders = ",".join("?" for _ in chunk)

            if not vis_list:
                # Outgoing callees (all distinct valid target nodes are unrevealed)
                for row in conn.execute(
                    f"""
                    SELECT d.from_node_id, COUNT(*) AS total_cnt
                    FROM (
                        SELECT DISTINCT e.from_node_id, e.to_node_id
                        FROM edges e
                        JOIN nodes t ON e.to_node_id = t.id
                        WHERE e.from_node_id IN ({placeholders})
                          AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                          {anon_t}
                    ) d
                    GROUP BY d.from_node_id
                    """,
                    chunk,
                ).fetchall():
                    entry = counts.get(row["from_node_id"])
                    if entry is not None:
                        total = int(row["total_cnt"])
                        entry["total_callees"] = total
                        entry["unrevealed_callees"] = total

                # Incoming callers (all distinct valid source nodes are unrevealed)
                for row in conn.execute(
                    f"""
                    SELECT d.to_node_id, COUNT(*) AS total_cnt
                    FROM (
                        SELECT DISTINCT e.to_node_id, e.from_node_id
                        FROM edges e
                        JOIN nodes s ON e.from_node_id = s.id
                        WHERE e.to_node_id IN ({placeholders})
                          AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                          {anon_s}
                    ) d
                    GROUP BY d.to_node_id
                    """,
                    chunk,
                ).fetchall():
                    entry = counts.get(row["to_node_id"])
                    if entry is not None:
                        total = int(row["total_cnt"])
                        entry["total_callers"] = total
                        entry["unrevealed_callers"] = total
            elif len(vis_list) <= _SQL_IN_CHUNK_SIZE:
                vis_placeholders = ",".join("?" for _ in vis_list)

                # Outgoing callees (distinct valid target nodes per source)
                for row in conn.execute(
                    f"""
                    SELECT
                        d.from_node_id,
                        COUNT(*) AS total_cnt,
                        SUM(CASE WHEN d.to_node_id NOT IN ({vis_placeholders}) THEN 1 ELSE 0 END)
                            AS unrevealed_cnt
                    FROM (
                        SELECT DISTINCT e.from_node_id, e.to_node_id
                        FROM edges e
                        JOIN nodes t ON e.to_node_id = t.id
                        WHERE e.from_node_id IN ({placeholders})
                          AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                          {anon_t}
                    ) d
                    GROUP BY d.from_node_id
                    """,
                    [*vis_list, *chunk],
                ).fetchall():
                    entry = counts.get(row["from_node_id"])
                    if entry is not None:
                        entry["total_callees"] = int(row["total_cnt"])
                        entry["unrevealed_callees"] = int(row["unrevealed_cnt"])

                # Incoming callers (distinct valid source nodes per target)
                for row in conn.execute(
                    f"""
                    SELECT
                        d.to_node_id,
                        COUNT(*) AS total_cnt,
                        SUM(CASE WHEN d.from_node_id NOT IN ({vis_placeholders}) THEN 1 ELSE 0 END)
                            AS unrevealed_cnt
                    FROM (
                        SELECT DISTINCT e.to_node_id, e.from_node_id
                        FROM edges e
                        JOIN nodes s ON e.from_node_id = s.id
                        WHERE e.to_node_id IN ({placeholders})
                          AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                          {anon_s}
                    ) d
                    GROUP BY d.to_node_id
                    """,
                    [*vis_list, *chunk],
                ).fetchall():
                    entry = counts.get(row["to_node_id"])
                    if entry is not None:
                        entry["total_callers"] = int(row["total_cnt"])
                        entry["unrevealed_callers"] = int(row["unrevealed_cnt"])
            else:
                # Large visible_ids (> _SQL_IN_CHUNK_SIZE): compute totals, then sum disjoint
                # visible chunks and subtract from totals to stay within SQLite bind limits.
                vis_callees: dict[str, int] = {}
                for row in conn.execute(
                    f"""
                    SELECT d.from_node_id, COUNT(*) AS total_cnt
                    FROM (
                        SELECT DISTINCT e.from_node_id, e.to_node_id
                        FROM edges e
                        JOIN nodes t ON e.to_node_id = t.id
                        WHERE e.from_node_id IN ({placeholders})
                          AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                          {anon_t}
                    ) d
                    GROUP BY d.from_node_id
                    """,
                    chunk,
                ).fetchall():
                    src_id = row["from_node_id"]
                    entry = counts.get(src_id)
                    if entry is not None:
                        entry["total_callees"] = int(row["total_cnt"])
                        vis_callees[src_id] = 0

                if vis_callees:
                    for j in range(0, len(vis_list), _SQL_IN_CHUNK_SIZE):
                        vis_chunk = vis_list[j : j + _SQL_IN_CHUNK_SIZE]
                        vis_placeholders = ",".join("?" for _ in vis_chunk)
                        for row in conn.execute(
                            f"""
                            SELECT d.from_node_id, COUNT(*) AS vis_cnt
                            FROM (
                                SELECT DISTINCT e.from_node_id, e.to_node_id
                                FROM edges e
                                JOIN nodes t ON e.to_node_id = t.id
                                WHERE e.from_node_id IN ({placeholders})
                                  AND e.to_node_id IN ({vis_placeholders})
                                  AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                                  {anon_t}
                            ) d
                            GROUP BY d.from_node_id
                            """,
                            [*chunk, *vis_chunk],
                        ).fetchall():
                            src_id = row["from_node_id"]
                            if src_id in vis_callees:
                                vis_callees[src_id] += int(row["vis_cnt"])
                    for src_id, vis_cnt in vis_callees.items():
                        counts[src_id]["unrevealed_callees"] = max(
                            0, counts[src_id]["total_callees"] - vis_cnt
                        )

                vis_callers: dict[str, int] = {}
                for row in conn.execute(
                    f"""
                    SELECT d.to_node_id, COUNT(*) AS total_cnt
                    FROM (
                        SELECT DISTINCT e.to_node_id, e.from_node_id
                        FROM edges e
                        JOIN nodes s ON e.from_node_id = s.id
                        WHERE e.to_node_id IN ({placeholders})
                          AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                          {anon_s}
                    ) d
                    GROUP BY d.to_node_id
                    """,
                    chunk,
                ).fetchall():
                    tgt_id = row["to_node_id"]
                    entry = counts.get(tgt_id)
                    if entry is not None:
                        entry["total_callers"] = int(row["total_cnt"])
                        vis_callers[tgt_id] = 0

                if vis_callers:
                    for j in range(0, len(vis_list), _SQL_IN_CHUNK_SIZE):
                        vis_chunk = vis_list[j : j + _SQL_IN_CHUNK_SIZE]
                        vis_placeholders = ",".join("?" for _ in vis_chunk)
                        for row in conn.execute(
                            f"""
                            SELECT d.to_node_id, COUNT(*) AS vis_cnt
                            FROM (
                                SELECT DISTINCT e.to_node_id, e.from_node_id
                                FROM edges e
                                JOIN nodes s ON e.from_node_id = s.id
                                WHERE e.to_node_id IN ({placeholders})
                                  AND e.from_node_id IN ({vis_placeholders})
                                  AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                                  {anon_s}
                            ) d
                            GROUP BY d.to_node_id
                            """,
                            [*chunk, *vis_chunk],
                        ).fetchall():
                            tgt_id = row["to_node_id"]
                            if tgt_id in vis_callers:
                                vis_callers[tgt_id] += int(row["vis_cnt"])
                    for tgt_id, vis_cnt in vis_callers.items():
                        counts[tgt_id]["unrevealed_callers"] = max(
                            0, counts[tgt_id]["total_callers"] - vis_cnt
                        )

        return counts

    def get_node_neighbor_counts(
        self,
        node_ids: list[str],
        *,
        show_anonymous: bool = False,
        visible_ids: set[str] | None = None,
    ) -> dict[str, dict[str, int]]:
        """Public wrapper returning caller/callee counts for given node IDs."""
        with self._get_conn() as conn:
            return self._query_neighbor_counts(
                conn,
                node_ids,
                show_anonymous=show_anonymous,
                visible_ids=visible_ids,
            )

    def _build_slice_response(
        self,
        conn: sqlite3.Connection,
        node_ids: list[str],
        *,
        show_anonymous: bool = False,
        mode: str = "slice",
        root_node_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Fetch projected node rows, induced edges, counts, and totals for a node ID slice."""
        total_nodes = int(conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
        total_edges = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])

        unique_ids = _dedupe_preserve_order(node_ids)
        if not unique_ids:
            payload: dict[str, Any] = {
                "nodes": [],
                "edges": [],
                "mode": mode,
                "total_nodes": total_nodes,
                "total_edges": total_edges,
            }
            if root_node_ids is not None:
                payload["root_node_ids"] = []
            return payload

        node_by_id: dict[str, dict[str, Any]] = {}
        for i in range(0, len(unique_ids), _SQL_IN_CHUNK_SIZE):
            chunk = unique_ids[i : i + _SQL_IN_CHUNK_SIZE]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT {_GRAPH_NODE_COLUMNS_NO_DOCSTRING} "
                f"FROM nodes WHERE id IN ({placeholders})",
                chunk,
            ).fetchall()
            for row in rows:
                node_by_id[row["id"]] = dict(row)

        # Preserve requested order while dropping any IDs no longer in DB
        ordered_ids = [nid for nid in unique_ids if nid in node_by_id]
        ordered_id_set = set(ordered_ids)

        edges: list[dict[str, Any]] = []
        if ordered_ids:
            for i in range(0, len(ordered_ids), _SQL_IN_CHUNK_SIZE):
                chunk = ordered_ids[i : i + _SQL_IN_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                edge_rows = conn.execute(
                    f"""
                    SELECT id, from_node_id, to_node_id, relation_type, call_line, confidence
                    FROM edges
                    WHERE from_node_id IN ({placeholders})
                    ORDER BY id
                    """,
                    chunk,
                ).fetchall()
                for erow in edge_rows:
                    if erow["to_node_id"] in ordered_id_set:
                        edges.append(dict(erow))

        neighbor_counts = self._query_neighbor_counts(
            conn,
            ordered_ids,
            show_anonymous=show_anonymous,
            visible_ids=ordered_id_set,
        )

        nodes: list[dict[str, Any]] = []
        for nid in ordered_ids:
            nd = node_by_id[nid]
            nc = neighbor_counts.get(nid, {})
            nd["total_callers"] = nc.get("total_callers", 0)
            nd["total_callees"] = nc.get("total_callees", 0)
            nd["unrevealed_callers"] = nc.get("unrevealed_callers", 0)
            nd["unrevealed_callees"] = nc.get("unrevealed_callees", 0)
            nodes.append(nd)

        payload = {
            "nodes": nodes,
            "edges": edges,
            "mode": mode,
            "total_nodes": total_nodes,
            "total_edges": total_edges,
        }
        if root_node_ids is not None:
            payload["root_node_ids"] = [nid for nid in root_node_ids if nid in ordered_id_set]
        return payload

    def get_root_slice_graph_data(self, show_anonymous: bool = False) -> dict[str, Any]:
        """Return bounded initial Explorer root slice matching findRootEntryPoints."""
        anon_n = "1=1" if show_anonymous else _non_anonymous_sql("n")
        anon_t = "" if show_anonymous else f" AND {_non_anonymous_sql('t')}"
        anon_s = "" if show_anonymous else f" AND {_non_anonymous_sql('s')}"

        has_outgoing_sql = (
            "EXISTS ("
            "SELECT 1 FROM edges e JOIN nodes t ON e.to_node_id = t.id "
            "WHERE e.from_node_id = n.id "
            "AND (e.relation_type IS NULL OR e.relation_type != 'defines')"
            f"{anon_t})"
        )
        no_incoming_sql = (
            "NOT EXISTS ("
            "SELECT 1 FROM edges e JOIN nodes s ON e.from_node_id = s.id "
            "WHERE e.to_node_id = n.id "
            "AND (e.relation_type IS NULL OR e.relation_type != 'defines')"
            f"{anon_s})"
        )
        primary_placeholders = ",".join("?" for _ in _PRIMARY_ROOT_NAMES)

        with self._get_conn() as conn:
            selected_roots: list[str] = []

            # Indexed lookups for primary CLI/main entrypoints (preserving ORDER BY n.rowid)
            main_rows_by_rowid: dict[int, str] = {}
            for sql, query_params in (
                (
                    f"""
                    SELECT n.rowid AS _rowid, n.id
                    FROM nodes n
                    WHERE LOWER(n.name) IN ({primary_placeholders})
                      AND {anon_n}
                    """,
                    _PRIMARY_ROOT_NAMES,
                ),
                (
                    f"""
                    SELECT n.rowid AS _rowid, n.id
                    FROM nodes n
                    WHERE LOWER(SUBSTR(n.name, -5)) = '_main'
                      AND {anon_n}
                    """,
                    (),
                ),
                (
                    f"""
                    SELECT n.rowid AS _rowid, n.id
                    FROM nodes n
                    WHERE LOWER(SUBSTR(n.name, -4)) = '_cli'
                      AND {anon_n}
                    """,
                    (),
                ),
            ):
                for row in conn.execute(sql, query_params).fetchall():
                    main_rows_by_rowid[row["_rowid"]] = row["id"]

            main_cands = [main_rows_by_rowid[rid] for rid in sorted(main_rows_by_rowid)]

            # Indexed lookup for HTTP API endpoints (preserving ORDER BY n.rowid)
            ep_cands = [
                r["id"]
                for r in conn.execute(
                    f"""
                    SELECT n.id
                    FROM nodes n
                    WHERE n.kind = 'endpoint'
                      AND {anon_n}
                    ORDER BY n.rowid
                    """
                ).fetchall()
            ]

            def _node_has_outgoing(nid: str) -> bool:
                row = conn.execute(
                    f"""
                    SELECT 1 FROM edges e
                    JOIN nodes t ON e.to_node_id = t.id
                    WHERE e.from_node_id = ?
                      AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                      {anon_t}
                    LIMIT 1
                    """,
                    (nid,),
                ).fetchone()
                return row is not None

            # 1. Up to 4 primary CLI/main entrypoints with outgoing calls
            for nid in main_cands:
                if nid not in selected_roots and _node_has_outgoing(nid):
                    selected_roots.append(nid)
                    if len(selected_roots) >= 4:
                        break

            # 2. Fill up to 8 with HTTP API endpoints that have outgoing calls
            if len(selected_roots) < 8:
                for nid in ep_cands:
                    if nid not in selected_roots and _node_has_outgoing(nid):
                        selected_roots.append(nid)
                        if len(selected_roots) >= 8:
                            break

            # 3. Fill remaining slots up to 8 from natural roots (0 callers, >0 callees)
            remaining = 8 - len(selected_roots)
            if remaining > 0:
                excl_sql = ""
                params: list[Any] = []
                if selected_roots:
                    ph = ",".join("?" for _ in selected_roots)
                    excl_sql = f" AND n.id NOT IN ({ph})"
                    params.extend(selected_roots)
                params.append(remaining)
                nat_rows = conn.execute(
                    f"""
                    SELECT n.id FROM nodes n
                    WHERE {anon_n}
                      AND (n.kind IS NULL OR n.kind NOT IN ('variable', 'module'))
                      AND {no_incoming_sql}
                      AND {has_outgoing_sql}{excl_sql}
                    ORDER BY n.rowid
                    LIMIT ?
                    """,
                    params,
                ).fetchall()
                for r in nat_rows:
                    selected_roots.append(r["id"])

            # Fallback 1: if none had calls, pick up to 8 from mainEntrypoints, then endpoints
            if not selected_roots:
                for nid in (*main_cands, *ep_cands):
                    if nid not in selected_roots:
                        selected_roots.append(nid)
                        if len(selected_roots) >= 8:
                            break

            # Fallback 2: Top 5 candidate nodes by out-degree (no callee expansion, matching JS)
            if not selected_roots:
                fb_top = conn.execute(
                    f"""
                    SELECT n.id,
                           (SELECT COUNT(*) FROM edges e JOIN nodes t ON e.to_node_id = t.id
                            WHERE e.from_node_id = n.id
                              AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                              {anon_t}) AS out_deg
                    FROM nodes n
                    WHERE {anon_n}
                    ORDER BY out_deg DESC, n.rowid ASC
                    LIMIT 5
                    """
                ).fetchall()
                final_ids = [r["id"] for r in fb_top]
                return self._build_slice_response(
                    conn,
                    final_ids,
                    show_anonymous=show_anonymous,
                    mode="roots",
                    root_node_ids=final_ids,
                )

            # Include roots PLUS up to 3 immediate 1st-level callees per root
            final_ids = list(selected_roots)
            seen_final = set(final_ids)
            for root_id in selected_roots:
                callee_rows = conn.execute(
                    f"""
                    SELECT e.to_node_id
                    FROM edges e
                    JOIN nodes t ON e.to_node_id = t.id
                    WHERE e.from_node_id = ?
                      AND (e.relation_type IS NULL OR e.relation_type != 'defines')
                      {anon_t}
                    ORDER BY e.id
                    LIMIT 3
                    """,
                    (root_id,),
                ).fetchall()
                for cr in callee_rows:
                    cid = cr["to_node_id"]
                    if cid not in seen_final:
                        seen_final.add(cid)
                        final_ids.append(cid)

            return self._build_slice_response(
                conn,
                final_ids,
                show_anonymous=show_anonymous,
                mode="roots",
                root_node_ids=final_ids,
            )

    def get_slice_graph_data(
        self, node_ids: list[str], show_anonymous: bool = False
    ) -> dict[str, Any]:
        """Return projected nodes, induced edges, and counts for a specific set of node IDs."""
        with self._get_conn() as conn:
            return self._build_slice_response(
                conn,
                node_ids,
                show_anonymous=show_anonymous,
                mode="slice",
            )

    def get_graph_summary_data(
        self,
        *,
        show_anonymous: bool = False,
        q: str | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        """Return lightweight symbol listing without docstrings/signatures/edges for TreeSidebar."""
        clauses: list[str] = []
        params: list[Any] = []

        if not show_anonymous:
            clauses.append(_non_anonymous_sql("n"))
        if kind and kind != "all":
            clauses.append("n.kind = ?")
            params.append(kind)
        if q and q.strip():
            term = f"%{q.strip().lower()}%"
            clauses.append(
                "(LOWER(n.name) LIKE ? OR LOWER(COALESCE(n.qualified_name, '')) LIKE ? "
                "OR LOWER(n.file_path) LIKE ?)"
            )
            params.extend([term, term, term])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._get_conn() as conn:
            total_nodes = int(conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
            total_edges = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
            rows = conn.execute(
                f"SELECT {_GRAPH_SUMMARY_NODE_COLUMNS} FROM nodes n {where_sql}",
                params,
            ).fetchall()
            nodes = [dict(r) for r in rows]

        return {
            "nodes": nodes,
            "edges": [],
            "mode": "summary",
            "total_nodes": total_nodes,
            "total_edges": total_edges,
        }

    def get_package_graph_data(self) -> dict[str, Any]:
        """Aggregate directory-level package nodes and cross-directory edges on the backend."""
        with self._get_conn() as conn:
            total_nodes = int(conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
            total_edges = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])

            node_rows = conn.execute("SELECT id, name, kind, file_path FROM nodes").fetchall()
            node_to_dir: dict[str, str] = {}
            dir_stats: dict[str, dict[str, Any]] = {}

            for r in node_rows:
                nid = r["id"]
                fp = r["file_path"] or ""
                d = _normalize_dir_path(fp)
                node_to_dir[nid] = d
                entry = dir_stats.get(d)
                if entry is None:
                    entry = {
                        "files": set(),
                        "symbol_count": 0,
                        "endpoint_count": 0,
                        "class_count": 0,
                        "function_count": 0,
                        "top_candidates": [],
                    }
                    dir_stats[d] = entry

                entry["files"].add(fp)
                entry["symbol_count"] += 1
                k = r["kind"] or ""
                if k == "endpoint":
                    entry["endpoint_count"] += 1
                elif k in ("class", "struct"):
                    entry["class_count"] += 1
                elif k == "function":
                    entry["function_count"] += 1

                # Keep at most 3 highest-priority preview symbols per directory
                weight = 3 if k == "endpoint" else (2 if k == "class" else 1)
                cands = entry["top_candidates"]
                if len(cands) < 3:
                    cands.append((weight, r["name"]))
                else:
                    min_idx = min(range(len(cands)), key=lambda idx: cands[idx][0])
                    if weight > cands[min_idx][0]:
                        cands[min_idx] = (weight, r["name"])

            packages: list[dict[str, Any]] = []
            for d, entry in dir_stats.items():
                sorted_cands = sorted(entry["top_candidates"], key=lambda x: -x[0])
                packages.append(
                    {
                        "dir": d,
                        "short_name": d.split("/")[-1] or d,
                        "file_count": len(entry["files"]),
                        "symbol_count": entry["symbol_count"],
                        "endpoint_count": entry["endpoint_count"],
                        "class_count": entry["class_count"],
                        "function_count": entry["function_count"],
                        "top_symbols": [name for _, name in sorted_cands[:3]],
                    }
                )

            edge_aggs: dict[tuple[str, str], dict[str, int]] = {}
            for er in conn.execute("SELECT from_node_id, to_node_id, relation_type FROM edges"):
                from_dir = node_to_dir.get(er["from_node_id"])
                to_dir = node_to_dir.get(er["to_node_id"])
                if from_dir and to_dir and from_dir != to_dir:
                    key = (from_dir, to_dir)
                    agg = edge_aggs.get(key)
                    if agg is None:
                        agg = {"calls": 0, "imports": 0, "routes": 0, "other": 0}
                        edge_aggs[key] = agg
                    rel = er["relation_type"]
                    if rel == "calls":
                        agg["calls"] += 1
                    elif rel == "imports":
                        agg["imports"] += 1
                    elif rel == "routes":
                        agg["routes"] += 1
                    else:
                        agg["other"] += 1

            package_edges = [
                {
                    "from_dir": from_dir,
                    "to_dir": to_dir,
                    **agg,
                }
                for (from_dir, to_dir), agg in edge_aggs.items()
            ]

        return {
            "packages": packages,
            "package_edges": package_edges,
            "mode": "packages",
            "total_nodes": total_nodes,
            "total_edges": total_edges,
        }
