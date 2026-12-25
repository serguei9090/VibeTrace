"""Staged AST symbol search using case-insensitive B-tree indexes and FTS5 trigram lookup."""

from __future__ import annotations

import logging
import sqlite3
import string
from typing import Any

logger = logging.getLogger(__name__)

_ASCII_LOWER_TABLE = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)

_AST_NODE_SELECT = (
    "rowid AS _rowid, id, name, qualified_name, kind, file_path, "
    "start_line, end_line, signature, docstring, centrality"
)

_AST_NODE_SELECT_N = (
    "n.rowid AS _rowid, n.id, n.name, n.qualified_name, n.kind, n.file_path, "
    "n.start_line, n.end_line, n.signature, n.docstring, n.centrality"
)

_TIER0_NAME_SQL = f"""
SELECT {_AST_NODE_SELECT}, 0 AS match_tier
FROM nodes
WHERE LOWER(name) = ?
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER0_QNAME_SQL = f"""
SELECT {_AST_NODE_SELECT}, 0 AS match_tier
FROM nodes
WHERE LOWER(qualified_name) = ?
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER1_NAME_BOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT}, 1 AS match_tier
FROM nodes
WHERE LOWER(name) >= ? AND LOWER(name) < ?
  AND LOWER(name) != ?
  AND LOWER(qualified_name) != ?
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER1_QNAME_BOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT}, 1 AS match_tier
FROM nodes
WHERE LOWER(qualified_name) >= ? AND LOWER(qualified_name) < ?
  AND LOWER(name) != ?
  AND LOWER(qualified_name) != ?
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER1_NAME_UNBOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT}, 1 AS match_tier
FROM nodes
WHERE LOWER(name) >= ?
  AND LOWER(name) != ?
  AND LOWER(qualified_name) != ?
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER1_QNAME_UNBOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT}, 1 AS match_tier
FROM nodes
WHERE LOWER(qualified_name) >= ?
  AND LOWER(name) != ?
  AND LOWER(qualified_name) != ?
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER2_TRIGRAM_BOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT_N}, 2 AS match_tier
FROM nodes_ast_trigram f
JOIN nodes n ON f.rowid = n.rowid
WHERE nodes_ast_trigram MATCH ?
  AND (
      LOWER(n.name) LIKE ? ESCAPE '\\'
      OR LOWER(n.qualified_name) LIKE ? ESCAPE '\\'
      OR LOWER(n.signature) LIKE ? ESCAPE '\\'
  )
  AND NOT (LOWER(n.name) >= ? AND LOWER(n.name) < ?)
  AND NOT (LOWER(n.qualified_name) >= ? AND LOWER(n.qualified_name) < ?)
ORDER BY n.centrality DESC, LENGTH(n.qualified_name) ASC, n.rowid ASC
LIMIT ?
"""

_TIER2_TRIGRAM_UNBOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT_N}, 2 AS match_tier
FROM nodes_ast_trigram f
JOIN nodes n ON f.rowid = n.rowid
WHERE nodes_ast_trigram MATCH ?
  AND (
      LOWER(n.name) LIKE ? ESCAPE '\\'
      OR LOWER(n.qualified_name) LIKE ? ESCAPE '\\'
      OR LOWER(n.signature) LIKE ? ESCAPE '\\'
  )
  AND NOT (LOWER(n.name) >= ?)
  AND NOT (LOWER(n.qualified_name) >= ?)
ORDER BY n.centrality DESC, LENGTH(n.qualified_name) ASC, n.rowid ASC
LIMIT ?
"""

_TIER2_LIKE_BOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT}, 2 AS match_tier
FROM nodes
WHERE (
    LOWER(name) LIKE ? ESCAPE '\\'
    OR LOWER(qualified_name) LIKE ? ESCAPE '\\'
    OR LOWER(signature) LIKE ? ESCAPE '\\'
)
  AND NOT (LOWER(name) >= ? AND LOWER(name) < ?)
  AND NOT (LOWER(qualified_name) >= ? AND LOWER(qualified_name) < ?)
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""

_TIER2_LIKE_UNBOUNDED_SQL = f"""
SELECT {_AST_NODE_SELECT}, 2 AS match_tier
FROM nodes
WHERE (
    LOWER(name) LIKE ? ESCAPE '\\'
    OR LOWER(qualified_name) LIKE ? ESCAPE '\\'
    OR LOWER(signature) LIKE ? ESCAPE '\\'
)
  AND NOT (LOWER(name) >= ?)
  AND NOT (LOWER(qualified_name) >= ?)
ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC
LIMIT ?
"""


def _sqlite_lower(value: str) -> str:
    """Lowercase ASCII letters only, matching SQLite's built-in LOWER()."""
    return value.translate(_ASCII_LOWER_TABLE)


def _prefix_upper_bound(prefix: str) -> str | None:
    """Return the tightest exclusive upper bound for a BINARY-collated prefix range."""
    for idx in range(len(prefix) - 1, -1, -1):
        code = ord(prefix[idx])
        if code < 0x10FFFF:
            next_code = 0xE000 if code == 0xD7FF else code + 1
            return prefix[:idx] + chr(next_code)
    return None


def _tier_sort_key(row: dict[str, Any]) -> tuple[bool, float, int, int]:
    """Match SQLite ORDER BY centrality DESC, LENGTH(qualified_name) ASC, rowid ASC."""
    centrality = row.get("centrality")
    qname = row.get("qualified_name") or ""
    rowid = int(row.get("_rowid", 0))
    return (
        centrality is None,
        -(float(centrality) if centrality is not None else 0.0),
        len(qname),
        rowid,
    )


def _merge_tier_rows(
    row_batches: list[list[sqlite3.Row]],
    seen_ids: set[str],
    limit: int,
) -> list[dict[str, Any]]:
    """Deduplicate candidate rows across column queries and return top `limit` sorted rows."""
    merged: dict[str, dict[str, Any]] = {}
    for batch in row_batches:
        for row in batch:
            row_dict = dict(row)
            row_id = row_dict["id"]
            if row_id not in seen_ids and row_id not in merged:
                merged[row_id] = row_dict
    ordered = sorted(merged.values(), key=_tier_sort_key)[:limit]
    for row_dict in ordered:
        row_dict.pop("_rowid", None)
        seen_ids.add(row_dict["id"])
    return ordered


def search_ast_exact_or_prefix_staged(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Execute staged Tier 0 (exact), Tier 1 (prefix), and Tier 2 (substring) AST search."""
    q = query.strip().removesuffix("()").strip()
    if not q or limit <= 0:
        return []

    q_lower = _sqlite_lower(q)
    upper = _prefix_upper_bound(q_lower)
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # Tier 0: Exact match via expression indexes on LOWER(name) and LOWER(qualified_name)
    t0_name = conn.execute(_TIER0_NAME_SQL, (q_lower, limit)).fetchall()
    t0_qname = conn.execute(_TIER0_QNAME_SQL, (q_lower, limit)).fetchall()
    results.extend(_merge_tier_rows([t0_name, t0_qname], seen_ids, limit))
    if len(results) >= limit:
        return results

    # Tier 1: Prefix match via bounded range predicates on expression indexes
    remaining = limit - len(results)
    if upper is not None:
        t1_name = conn.execute(
            _TIER1_NAME_BOUNDED_SQL, (q_lower, upper, q_lower, q_lower, remaining)
        ).fetchall()
        t1_qname = conn.execute(
            _TIER1_QNAME_BOUNDED_SQL, (q_lower, upper, q_lower, q_lower, remaining)
        ).fetchall()
    else:
        t1_name = conn.execute(
            _TIER1_NAME_UNBOUNDED_SQL, (q_lower, q_lower, q_lower, remaining)
        ).fetchall()
        t1_qname = conn.execute(
            _TIER1_QNAME_UNBOUNDED_SQL, (q_lower, q_lower, q_lower, remaining)
        ).fetchall()

    results.extend(_merge_tier_rows([t1_name, t1_qname], seen_ids, remaining))
    if len(results) >= limit:
        return results

    # Tier 2: Substring match via FTS5 trigram (len >= 3) or LIKE fallback (len < 3)
    remaining = limit - len(results)
    escaped_q = q_lower.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    sub = f"%{escaped_q}%"
    t2_rows: list[sqlite3.Row] | None = None

    if len(q) >= 3:
        fts_phrase = '"' + q.replace('"', '""') + '"'
        try:
            if upper is not None:
                t2_rows = conn.execute(
                    _TIER2_TRIGRAM_BOUNDED_SQL,
                    (fts_phrase, sub, sub, sub, q_lower, upper, q_lower, upper, remaining),
                ).fetchall()
            else:
                t2_rows = conn.execute(
                    _TIER2_TRIGRAM_UNBOUNDED_SQL,
                    (fts_phrase, sub, sub, sub, q_lower, q_lower, remaining),
                ).fetchall()
        except sqlite3.OperationalError as exc:
            logger.debug("Trigram AST search fallback for query %r: %s", q, exc)
            t2_rows = None

    if t2_rows is None:
        if upper is not None:
            t2_rows = conn.execute(
                _TIER2_LIKE_BOUNDED_SQL,
                (sub, sub, sub, q_lower, upper, q_lower, upper, remaining),
            ).fetchall()
        else:
            t2_rows = conn.execute(
                _TIER2_LIKE_UNBOUNDED_SQL,
                (sub, sub, sub, q_lower, q_lower, remaining),
            ).fetchall()

    for row in t2_rows:
        row_dict = dict(row)
        row_dict.pop("_rowid", None)
        if row_dict["id"] not in seen_ids:
            seen_ids.add(row_dict["id"])
            results.append(row_dict)
            if len(results) >= limit:
                break

    return results
