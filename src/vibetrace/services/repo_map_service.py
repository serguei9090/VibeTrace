"""Repo Map generator with PageRank centrality pruning and token budget constraints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vibetrace.constants import CHARS_PER_TOKEN
from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.db_queries import _clean_path


def estimate_tokens(text: str) -> int:
    """Fast empirical token estimation for code and markdown."""
    return max(1, int(len(text) / CHARS_PER_TOKEN))


class RepoMapService:
    """Generates compact, centrality-ranked repository maps bounded by a token budget."""

    @classmethod
    def generate_budgeted_repo_map(
        cls,
        db: IndexerDB,
        scope_path: str = ".",
        budget_tokens: int = 1024,
        project_root: Path | None = None,
    ) -> dict[str, Any]:
        """Build a PageRank-prioritized symbol map strictly bounded within budget_tokens."""
        clean_scope = _clean_path(scope_path).rstrip("/")
        is_root = clean_scope in ("", ".", "./")
        like_pattern = f"{clean_scope}/%"

        current_text = (
            f"# Repository Map (Scope: `{scope_path}` | Budget: {budget_tokens} tokens)\n\n"
        )
        current_chars = len(current_text)

        # Reserve headroom for footer disclaimer if pruning occurs
        footer_reserve = 20
        effective_budget = max(budget_tokens - footer_reserve, 32)
        max_chars = int(effective_budget * CHARS_PER_TOKEN)

        selected_by_file: dict[str, list[dict[str, Any]]] = {}
        included_count = 0

        with db._get_conn() as conn:
            if is_root:
                count_row = conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM nodes
                    WHERE kind IN ('function', 'class', 'method', 'endpoint', 'struct', 'trait')
                    """
                ).fetchone()
            else:
                count_row = conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM nodes
                    WHERE (file_path = ? OR file_path LIKE ?)
                      AND kind IN ('function', 'class', 'method', 'endpoint', 'struct', 'trait')
                    """,
                    (clean_scope, like_pattern),
                ).fetchone()

            total_symbols = int(count_row[0]) if count_row is not None else 0
            if total_symbols == 0:
                return {
                    "scope_path": scope_path,
                    "budget_tokens": budget_tokens,
                    "estimated_tokens": 0,
                    "total_symbols": 0,
                    "included_symbols": 0,
                    "pruned_symbols": 0,
                    "files": {},
                    "formatted_map": f"No symbols found in scope `{scope_path}`.",
                }

            # Greedily include symbols by descending centrality until token budget is consumed.
            # Shortest possible formatted line ("class  (L1)\n") is 12 chars.
            if max_chars > current_chars:
                row_limit = (max_chars - current_chars) // 12 + 1
                if is_root:
                    cursor = conn.execute(
                        """
                        SELECT name, kind, signature, start_line, file_path, centrality
                        FROM nodes
                        WHERE kind IN ('function', 'class', 'method', 'endpoint', 'struct', 'trait')
                        ORDER BY centrality DESC, file_path ASC, start_line ASC, id ASC
                        LIMIT ?
                        """,
                        (row_limit,),
                    )
                else:
                    cursor = conn.execute(
                        """
                        SELECT name, kind, signature, start_line, file_path, centrality
                        FROM nodes
                        WHERE (file_path = ? OR file_path LIKE ?)
                          AND kind IN ('function', 'class', 'method', 'endpoint', 'struct', 'trait')
                        ORDER BY centrality DESC, file_path ASC, start_line ASC, id ASC
                        LIMIT ?
                        """,
                        (clean_scope, like_pattern, row_limit),
                    )

                try:
                    for row in cursor:
                        fpath = row["file_path"]
                        name = row["name"]
                        kind = row["kind"]
                        raw_sig = row["signature"]
                        sig = raw_sig or ""
                        if sig.startswith("("):
                            sig = f"{name}{sig}"
                        elif not sig:
                            sig = f"{name}()"
                        sig = " ".join(sig.split())
                        raw_start_line = row["start_line"]
                        sline = raw_start_line or 1

                        # Format line candidate
                        prefix = "  " if kind in ("method", "function") else ""
                        line_str = f"{prefix}{kind} {sig} (L{sline})\n"

                        # Check if this file is already in the map
                        header_str = f"{fpath}:\n" if fpath not in selected_by_file else ""
                        added_chars = len(header_str) + len(line_str)

                        if current_chars + added_chars > max_chars:
                            # Stop if adding this symbol exceeds the effective budget envelope
                            break

                        if fpath not in selected_by_file:
                            selected_by_file[fpath] = []
                            current_text += header_str

                        selected_by_file[fpath].append(
                            {
                                "name": name,
                                "kind": kind,
                                "signature": raw_sig,
                                "start_line": raw_start_line,
                                "centrality": row["centrality"],
                            }
                        )
                        current_text += line_str
                        current_chars += added_chars
                        included_count += 1
                finally:
                    cursor.close()

        pruned_count = total_symbols - included_count
        if pruned_count > 0:
            current_text += (
                f"\n[+ {pruned_count} lower-centrality symbols pruned "
                f"to fit {budget_tokens} token budget]"
            )

        return {
            "scope_path": scope_path,
            "budget_tokens": budget_tokens,
            "estimated_tokens": estimate_tokens(current_text),
            "total_symbols": total_symbols,
            "included_symbols": included_count,
            "pruned_symbols": pruned_count,
            "files": selected_by_file,
            "formatted_map": current_text.strip(),
        }
