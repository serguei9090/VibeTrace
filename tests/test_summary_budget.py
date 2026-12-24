"""Unit tests for token-budgeted repo map service."""

from pathlib import Path

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.models import Node
from vibetrace.services.repo_map_service import RepoMapService, estimate_tokens


def test_budgeted_repo_map_respects_token_envelope(tmp_path: Path):
    db_path = tmp_path / "test_repo_map.db"
    db = IndexerDB(db_path)

    # Insert 20 nodes with varying centrality across two files
    for i in range(1, 21):
        fpath = "src/core.py" if i <= 10 else "src/utils.py"
        db.upsert_node(
            Node(
                id=f"{fpath}::func_{i}",
                name=f"func_{i}",
                qualified_name=f"func_{i}",
                kind="function",
                file_path=fpath,
                start_line=i * 10,
                end_line=i * 10 + 5,
                signature=f"func_{i}(arg: int) -> bool",
                centrality=float(i * 0.1),
            )
        )

    # Test small budget: 150 tokens
    res_small = RepoMapService.generate_budgeted_repo_map(db, budget_tokens=150)
    assert res_small["total_symbols"] == 20
    assert res_small["included_symbols"] < 20
    assert res_small["pruned_symbols"] > 0
    assert res_small["estimated_tokens"] <= 150
    assert "lower-centrality symbols pruned" in res_small["formatted_map"]

    # Test large budget: 4096 tokens
    res_large = RepoMapService.generate_budgeted_repo_map(db, budget_tokens=4096)
    assert res_large["total_symbols"] == 20
    assert res_large["included_symbols"] == 20
    assert res_large["pruned_symbols"] == 0


def test_estimate_tokens():
    text = "def hello_world(param1: str) -> bool:\n    return True\n"
    tokens = estimate_tokens(text)
    assert tokens > 0
    assert tokens < len(text)


def _reference_unbounded_repo_map(
    db: IndexerDB, scope_path: str = ".", budget_tokens: int = 1024
) -> dict:
    """Reference implementation matching the original full-table scan behavior."""
    from vibetrace.constants import CHARS_PER_TOKEN
    from vibetrace.indexer.db_queries import _clean_path

    clean_scope = _clean_path(scope_path).rstrip("/")
    is_root = clean_scope in ("", ".", "./")
    with db._get_conn() as conn:
        if is_root:
            cursor = conn.execute(
                """
                SELECT name, kind, signature, start_line, file_path, centrality
                FROM nodes
                WHERE kind IN ('function', 'class', 'method', 'endpoint', 'struct', 'trait')
                ORDER BY centrality DESC, file_path ASC, start_line ASC, id ASC
                """
            )
        else:
            cursor = conn.execute(
                """
                SELECT name, kind, signature, start_line, file_path, centrality
                FROM nodes
                WHERE (file_path = ? OR file_path LIKE ?)
                  AND kind IN ('function', 'class', 'method', 'endpoint', 'struct', 'trait')
                ORDER BY centrality DESC, file_path ASC, start_line ASC, id ASC
                """,
                (clean_scope, f"{clean_scope}/%"),
            )
        all_rows = [dict(r) for r in cursor.fetchall()]

    total_symbols = len(all_rows)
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

    selected_by_file: dict[str, list[dict]] = {}
    included_count = 0
    current_text = f"# Repository Map (Scope: `{scope_path}` | Budget: {budget_tokens} tokens)\n\n"
    current_chars = len(current_text)
    effective_budget = max(budget_tokens - 20, 32)
    max_chars = int(effective_budget * CHARS_PER_TOKEN)

    for row in all_rows:
        fpath = row["file_path"]
        name = row["name"]
        kind = row["kind"]
        sig = row.get("signature") or ""
        if sig.startswith("("):
            sig = f"{name}{sig}"
        elif not sig:
            sig = f"{name}()"
        sig = " ".join(sig.split())
        sline = row.get("start_line") or 1
        prefix = "  " if kind in ("method", "function") else ""
        line_str = f"{prefix}{kind} {sig} (L{sline})\n"
        header_str = f"{fpath}:\n" if fpath not in selected_by_file else ""
        added_chars = len(header_str) + len(line_str)
        if current_chars + added_chars > max_chars:
            break
        if fpath not in selected_by_file:
            selected_by_file[fpath] = []
            current_text += header_str
        selected_by_file[fpath].append(row)
        current_text += line_str
        current_chars += added_chars
        included_count += 1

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
        "files": {
            f: [
                {
                    "name": r["name"],
                    "kind": r["kind"],
                    "signature": r.get("signature"),
                    "start_line": r.get("start_line"),
                    "centrality": r.get("centrality", 0.0),
                }
                for r in rows
            ]
            for f, rows in selected_by_file.items()
        },
        "formatted_map": current_text.strip(),
    }


def _seed_scoped_db(tmp_path: Path) -> IndexerDB:
    db = IndexerDB(tmp_path / "scoped.db")
    nodes = [
        Node(
            id="src/core.py::CoreService",
            name="CoreService",
            qualified_name="CoreService",
            kind="class",
            file_path="src/core.py",
            start_line=10,
            end_line=50,
            signature="CoreService",
            centrality=0.9,
        ),
        Node(
            id="src/core.py::run",
            name="run",
            qualified_name="CoreService.run",
            kind="method",
            file_path="src/core.py",
            start_line=20,
            end_line=30,
            signature="(self, x: int) -> None",
            centrality=0.7,
        ),
        Node(
            id="src/sub/a.py::alpha",
            name="alpha",
            qualified_name="alpha",
            kind="function",
            file_path="src/sub/a.py",
            start_line=5,
            end_line=10,
            signature="",
            centrality=0.8,
        ),
        Node(
            id="src/sub/b.py::beta",
            name="beta",
            qualified_name="beta",
            kind="function",
            file_path="src/sub/b.py",
            start_line=15,
            end_line=25,
            signature="beta(v: str)",
            centrality=0.6,
        ),
        Node(
            id="src/sub_other/c.py::gamma",
            name="gamma",
            qualified_name="gamma",
            kind="function",
            file_path="src/sub_other/c.py",
            start_line=1,
            end_line=5,
            signature="gamma()",
            centrality=0.95,
        ),
        # Non-symbol kind should be excluded from counts and output
        Node(
            id="src/core.py::CONST",
            name="CONST",
            qualified_name="CONST",
            kind="variable",
            file_path="src/core.py",
            start_line=1,
            end_line=1,
            signature=None,
            centrality=1.0,
        ),
    ]
    for node in nodes:
        db.upsert_node(node)
    return db


def test_budgeted_repo_map_root_sub_and_file_scopes(tmp_path: Path):
    db = _seed_scoped_db(tmp_path)

    # Root scope variants
    for root_scope in (".", "", "./"):
        res = RepoMapService.generate_budgeted_repo_map(
            db, scope_path=root_scope, budget_tokens=4096
        )
        assert res == _reference_unbounded_repo_map(db, scope_path=root_scope, budget_tokens=4096)
        assert res["total_symbols"] == 5
        assert res["included_symbols"] == 5
        assert res["pruned_symbols"] == 0

    # Subdirectory scope should include src/sub/* but not src/sub_other/*
    res_sub = RepoMapService.generate_budgeted_repo_map(
        db, scope_path="src/sub", budget_tokens=4096
    )
    assert res_sub == _reference_unbounded_repo_map(db, scope_path="src/sub", budget_tokens=4096)
    assert res_sub["total_symbols"] == 2
    assert set(res_sub["files"].keys()) == {"src/sub/a.py", "src/sub/b.py"}

    # Exact file scope
    res_file = RepoMapService.generate_budgeted_repo_map(
        db, scope_path="src/core.py", budget_tokens=4096
    )
    assert res_file == _reference_unbounded_repo_map(
        db, scope_path="src/core.py", budget_tokens=4096
    )
    assert res_file["total_symbols"] == 2
    assert list(res_file["files"].keys()) == ["src/core.py"]


def test_budgeted_repo_map_centrality_ties_preserve_deterministic_order(tmp_path: Path):
    db = IndexerDB(tmp_path / "ties.db")
    # Insert out-of-order rows with identical centrality
    specs = [
        ("src/b.py", "b_late", 30),
        ("src/a.py", "a_late", 20),
        ("src/a.py", "a_early", 5),
        ("src/b.py", "b_early", 10),
        ("src/c.py", "c_only", 1),
    ]
    for fpath, name, start_line in specs:
        db.upsert_node(
            Node(
                id=f"{fpath}::{name}",
                name=name,
                qualified_name=name,
                kind="function",
                file_path=fpath,
                start_line=start_line,
                end_line=start_line + 2,
                signature=f"{name}()",
                centrality=0.5,
            )
        )

    for budget in (60, 120, 4096):
        res = RepoMapService.generate_budgeted_repo_map(db, budget_tokens=budget)
        expected = _reference_unbounded_repo_map(db, budget_tokens=budget)
        assert res == expected

    full = RepoMapService.generate_budgeted_repo_map(db, budget_tokens=4096)
    assert list(full["files"].keys()) == ["src/a.py", "src/b.py", "src/c.py"]
    assert [s["name"] for s in full["files"]["src/a.py"]] == ["a_early", "a_late"]
    assert [s["name"] for s in full["files"]["src/b.py"]] == ["b_early", "b_late"]


def test_budgeted_repo_map_empty_scope(tmp_path: Path):
    db = _seed_scoped_db(tmp_path)

    res_missing = RepoMapService.generate_budgeted_repo_map(
        db, scope_path="does/not/exist", budget_tokens=512
    )
    assert res_missing == _reference_unbounded_repo_map(
        db, scope_path="does/not/exist", budget_tokens=512
    )
    assert res_missing["total_symbols"] == 0
    assert res_missing["included_symbols"] == 0
    assert res_missing["pruned_symbols"] == 0
    assert res_missing["files"] == {}
    assert res_missing["formatted_map"] == "No symbols found in scope `does/not/exist`."

    empty_db = IndexerDB(tmp_path / "empty.db")
    res_empty = RepoMapService.generate_budgeted_repo_map(empty_db, budget_tokens=512)
    assert res_empty["total_symbols"] == 0
    assert res_empty["files"] == {}


def test_budgeted_repo_map_budget_smaller_than_header(tmp_path: Path):
    db = IndexerDB(tmp_path / "tiny_budget.db")
    long_scope = "src/" + "/".join(["very_long_segment"] * 12)
    fpath = f"{long_scope}/module.py"
    db.upsert_node(
        Node(
            id=f"{fpath}::fn",
            name="fn",
            qualified_name="fn",
            kind="function",
            file_path=fpath,
            start_line=1,
            end_line=2,
            signature="fn()",
            centrality=1.0,
        )
    )

    # Track SQL statements to verify row query is skipped when max_chars <= current_chars
    executed_sql: list[str] = []
    orig_get_conn = db._get_conn

    from contextlib import contextmanager

    @contextmanager
    def traced_conn():
        with orig_get_conn() as conn:
            conn.set_trace_callback(executed_sql.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    db._get_conn = traced_conn  # type: ignore[method-assign]

    res = RepoMapService.generate_budgeted_repo_map(db, scope_path=long_scope, budget_tokens=32)
    expected = _reference_unbounded_repo_map(db, scope_path=long_scope, budget_tokens=32)
    assert res == expected
    assert res["total_symbols"] == 1
    assert res["included_symbols"] == 0
    assert res["pruned_symbols"] == 1
    assert res["files"] == {}
    assert any("COUNT(*)" in sql for sql in executed_sql)
    assert not any("LIMIT" in sql for sql in executed_sql)


def test_budgeted_repo_map_bounded_query_equivalence_and_row_limit_regression(tmp_path: Path):
    db = IndexerDB(tmp_path / "large.db")
    num_symbols = 5000
    rows = [
        (
            f"src/pkg_{i % 50}/mod_{i % 10}.py::sym_{i}",
            f"sym_{i}",
            f"sym_{i}",
            None,
            "class" if i % 7 == 0 else "function",
            f"src/pkg_{i % 50}/mod_{i % 10}.py",
            (i % 400) + 1,
            (i % 400) + 10,
            f"sym_{i}(a: int, b: str) -> bool",
            None,
            None,
            None,
            float((i * 104729) % 1000) / 1000.0,
        )
        for i in range(num_symbols)
    ]
    with db._get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO nodes (
                id, name, qualified_name, parent_id, kind, file_path,
                start_line, end_line, signature, docstring, decorators, visibility, centrality
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )

    expected = _reference_unbounded_repo_map(db, scope_path=".", budget_tokens=1024)

    # Intercept cursor iteration to count how many symbol rows are actually fetched
    from contextlib import contextmanager

    rows_fetched = 0
    executed_sql: list[str] = []

    class CountingCursor:
        def __init__(self, inner):
            self._inner = inner

        def fetchone(self):
            return self._inner.fetchone()

        def close(self):
            self._inner.close()

        def __iter__(self):
            nonlocal rows_fetched
            for r in self._inner:
                rows_fetched += 1
                yield r

    class CountingConn:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, params=()):
            executed_sql.append(sql)
            return CountingCursor(self._inner.execute(sql, params))

    orig_get_conn = db._get_conn

    @contextmanager
    def counting_conn():
        with orig_get_conn() as conn:
            yield CountingConn(conn)

    db._get_conn = counting_conn  # type: ignore[method-assign]

    actual = RepoMapService.generate_budgeted_repo_map(db, scope_path=".", budget_tokens=1024)

    assert actual == expected
    assert actual["total_symbols"] == num_symbols
    assert actual["included_symbols"] > 0
    assert actual["pruned_symbols"] == num_symbols - actual["included_symbols"]
    assert any("LIMIT ?" in sql for sql in executed_sql)
    # Only the included rows plus the 1 row that triggered the budget break should be read
    assert rows_fetched == actual["included_symbols"] + 1
    assert rows_fetched < num_symbols // 10
