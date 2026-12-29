"""Regression tests for scoped connections, batched disambiguation, and cached file reads."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from vibetrace.indexer.db import Edge, IndexerDB, Node
from vibetrace.services.caller_guard import (
    CallerGuardService,
    _read_file_lines_cached,
)
from vibetrace.services.diagnose_service import DiagnoseService
from vibetrace.services.trace_service import read_file_lines


def _count_connects(monkeypatch: pytest.MonkeyPatch, fn: Any) -> tuple[int, Any]:
    real_connect = sqlite3.connect
    connect_calls = 0

    def wrapped_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        nonlocal connect_calls
        connect_calls += 1
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", wrapped_connect)
    result = fn()
    return connect_calls, result


def _build_multi_caller_workspace(tmp_path: Path) -> tuple[IndexerDB, Path]:
    """Create a disk-backed DB and source files with 40 call sites across 5 caller files."""
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)

    target_file = src_dir / "core.py"
    target_file.write_text(
        "def shared_fn(x: int) -> int:\n"
        '    """Core shared helper."""\n'
        "    return x + 1\n\n"
        "def other_fn(x: int) -> int:\n"
        "    return x * 2\n",
        encoding="utf-8",
    )

    nodes: list[Node] = [
        Node(
            id="src/core.py::shared_fn",
            name="shared_fn",
            qualified_name="core.shared_fn",
            kind="function",
            file_path="src/core.py",
            start_line=1,
            end_line=3,
            signature="(x: int) -> int",
        ),
        Node(
            id="src/core.py::other_fn",
            name="other_fn",
            qualified_name="core.other_fn",
            kind="function",
            file_path="src/core.py",
            start_line=5,
            end_line=6,
            signature="(x: int) -> int",
        ),
    ]
    edges: list[Edge] = []

    for f_idx in range(5):
        rel_path = f"src/caller_{f_idx}.py"
        lines = ["from .core import shared_fn, other_fn", ""]
        line_no = 3
        for c_idx in range(8):
            fn_name = f"caller_{f_idx}_{c_idx}"
            start_ln = line_no
            call_ln = line_no + 1
            other_call_ln = line_no + 2
            end_ln = line_no + 2
            lines.append(f"def {fn_name}(v: int) -> int:")
            lines.append(f"    a = shared_fn(v + {c_idx})")
            lines.append("    return other_fn(a)")
            lines.append("")
            line_no += 4

            cid = f"{rel_path}::{fn_name}"
            nodes.append(
                Node(
                    id=cid,
                    name=fn_name,
                    qualified_name=f"caller_{f_idx}.{fn_name}",
                    kind="function",
                    file_path=rel_path,
                    start_line=start_ln,
                    end_line=end_ln,
                )
            )
            edges.append(
                Edge(
                    from_node_id=cid,
                    to_node_id="src/core.py::shared_fn",
                    relation_type="calls",
                    call_line=call_ln,
                )
            )
            edges.append(
                Edge(
                    from_node_id=cid,
                    to_node_id="src/core.py::other_fn",
                    relation_type="calls",
                    call_line=other_call_ln,
                )
            )

        (tmp_path / rel_path).write_text("\n".join(lines), encoding="utf-8")

    # Add a route caller, an L2 caller, and a test referencing shared_fn via non-call edge
    routes_file = src_dir / "routes.py"
    routes_file.write_text(
        "def route_handler() -> int:\n    return shared_fn(0)\n",
        encoding="utf-8",
    )
    nodes.append(
        Node(
            id="src/routes.py::route_handler",
            name="route_handler",
            qualified_name="routes.route_handler",
            kind="function",
            file_path="src/routes.py",
            start_line=1,
            end_line=2,
        )
    )
    edges.append(
        Edge(
            from_node_id="src/routes.py::route_handler",
            to_node_id="src/core.py::shared_fn",
            relation_type="routes",
            call_line=2,
        )
    )

    l2_file = src_dir / "entry.py"
    l2_file.write_text(
        "def top_entry() -> int:\n    return caller_0_0(1)\n",
        encoding="utf-8",
    )
    nodes.append(
        Node(
            id="src/entry.py::top_entry",
            name="top_entry",
            qualified_name="entry.top_entry",
            kind="function",
            file_path="src/entry.py",
            start_line=1,
            end_line=2,
        )
    )
    edges.append(
        Edge(
            from_node_id="src/entry.py::top_entry",
            to_node_id="src/caller_0.py::caller_0_0",
            relation_type="calls",
            call_line=2,
        )
    )

    test_file = src_dir / "test_core.py"
    test_file.write_text(
        "def test_shared_ref() -> None:\n    assert shared_fn is not None\n",
        encoding="utf-8",
    )
    nodes.append(
        Node(
            id="src/test_core.py::test_shared_ref",
            name="test_shared_ref",
            qualified_name="test_core.test_shared_ref",
            kind="function",
            file_path="src/test_core.py",
            start_line=1,
            end_line=2,
        )
    )
    edges.append(
        Edge(
            from_node_id="src/test_core.py::test_shared_ref",
            to_node_id="src/core.py::shared_fn",
            relation_type="references",
            call_line=2,
        )
    )

    db = IndexerDB(str(tmp_path / "perf.db"))
    db.batch_save_workspace_index([("src/bulk.py", "h1", nodes, edges, None, None)])
    return db, tmp_path


def test_caller_guard_single_connection_single_and_ambiguous_disambiguation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """get_caller_guard opens 1 connection on single & 5-candidate symbols and batches neighbors."""
    db = IndexerDB(str(tmp_path / "ambig.db"))
    nodes: list[Node] = []
    edges: list[Edge] = []

    # Create 5 ambiguous definitions of `process`
    for idx in range(5):
        rel = f"src/mod_{idx}.py"
        (tmp_path / "src").mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("def process(x):\n    return x\n", encoding="utf-8")
        nid = f"{rel}::process"
        nodes.append(
            Node(
                id=nid,
                name="process",
                qualified_name=f"mod_{idx}.process",
                kind="function",
                file_path=rel,
                start_line=1,
                end_line=2,
            )
        )
        # Candidate idx=3 gets the most callers (4 callers), others get idx callers
        num_callers = 4 if idx == 3 else (idx % 3)
        for c in range(num_callers):
            caller_file = f"src/use_{idx}.py"
            caller_id = f"{caller_file}::use_{idx}_{c}"
            nodes.append(
                Node(
                    id=caller_id,
                    name=f"use_{idx}_{c}",
                    qualified_name=f"use_{idx}.use_{idx}_{c}",
                    kind="function",
                    file_path=caller_file,
                    start_line=c + 1,
                    end_line=c + 1,
                )
            )
            edges.append(
                Edge(
                    from_node_id=caller_id,
                    to_node_id=nid,
                    relation_type="calls",
                    call_line=c + 1,
                )
            )
            # Also add a non-call import edge that must NOT be counted
            edges.append(
                Edge(
                    from_node_id=caller_id,
                    to_node_id=nid,
                    relation_type="imports",
                    call_line=1,
                )
            )

    # Single-match symbol
    (tmp_path / "src" / "unique.py").write_text("def unique_fn():\n    pass\n", encoding="utf-8")
    nodes.append(
        Node(
            id="src/unique.py::unique_fn",
            name="unique_fn",
            qualified_name="unique.unique_fn",
            kind="function",
            file_path="src/unique.py",
            start_line=1,
            end_line=2,
        )
    )
    edges.append(
        Edge(
            from_node_id="src/mod_0.py::process",
            to_node_id="src/unique.py::unique_fn",
            relation_type="calls",
            call_line=2,
        )
    )

    db.batch_save_workspace_index([("src/ambig_bulk.py", "ha", nodes, edges, None, None)])

    # 1. Single-match symbol opens 1 SQLite connection
    single_conns, single_report = _count_connects(
        monkeypatch, lambda: CallerGuardService.get_caller_guard(db, tmp_path, "unique_fn")
    )
    assert single_conns == 1
    assert single_report.found is True
    assert single_report.total_callers == 1

    # 2. 5-candidate ambiguous symbol opens 1 SQLite connection and executes 1 neighbor query
    batch_calls = 0
    single_neighbor_calls = 0
    orig_batch = db.get_neighbors_batch
    orig_single = db.get_neighbors

    def counted_batch(*args: Any, **kwargs: Any) -> Any:
        nonlocal batch_calls
        batch_calls += 1
        return orig_batch(*args, **kwargs)

    def counted_single(*args: Any, **kwargs: Any) -> Any:
        nonlocal single_neighbor_calls
        single_neighbor_calls += 1
        return orig_single(*args, **kwargs)

    monkeypatch.setattr(db, "get_neighbors_batch", counted_batch)
    monkeypatch.setattr(db, "get_neighbors", counted_single)

    ambig_conns, ambig_report = _count_connects(
        monkeypatch, lambda: CallerGuardService.get_caller_guard(db, tmp_path, "process")
    )
    assert ambig_conns == 1
    assert batch_calls == 1
    assert single_neighbor_calls == 0
    assert ambig_report.found is True
    assert ambig_report.file_path == "src/mod_3.py"
    assert ambig_report.total_callers == 4
    assert len(ambig_report.alternative_candidates) == 4


def test_caller_guard_reads_each_distinct_file_once_and_supports_no_snippets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each distinct caller file is read once per request; include_snippets=False reads 0 files."""
    db, root = _build_multi_caller_workspace(tmp_path)

    read_paths: list[Path] = []
    orig_read_text = Path.read_text

    def tracked_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        read_paths.append(self.resolve())
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", tracked_read_text)

    # 1. With snippets enabled (default): 41 call sites across 6 files -> 6 file reads
    report = CallerGuardService.get_caller_guard(db, root, "shared_fn")
    assert report.found is True
    assert report.total_callers == 41  # 40 calls + 1 route
    assert len(read_paths) == 6
    assert len(set(read_paths)) == 6
    assert all(c.call_snippet is not None and "shared_fn" in c.call_snippet for c in report.callers)

    # 2. Fresh request reads fresh contents from disk (no cross-request cache)
    caller_0 = root / "src" / "caller_0.py"
    caller_0.write_text(
        caller_0.read_text(encoding="utf-8").replace("shared_fn(v + 0)", "shared_fn(v + 999)"),
        encoding="utf-8",
    )
    read_paths.clear()
    fresh_report = CallerGuardService.get_caller_guard(db, root, "shared_fn")
    assert len(read_paths) == 6
    first_caller = next(c for c in fresh_report.callers if c.caller_name == "caller_0_0")
    assert first_caller.call_snippet is not None
    assert "shared_fn(v + 999)" in first_caller.call_snippet

    # 3. With include_snippets=False: 0 file reads and call_snippet is None
    read_paths.clear()
    no_snip_report = CallerGuardService.get_caller_guard(
        db, root, "shared_fn", include_snippets=False
    )
    assert len(read_paths) == 0
    assert no_snip_report.found is True
    assert no_snip_report.total_callers == fresh_report.total_callers
    assert all(c.call_snippet is None for c in no_snip_report.callers)
    assert [
        (c.caller_name, c.caller_file, c.call_line, c.relation_type) for c in no_snip_report.callers
    ] == [
        (c.caller_name, c.caller_file, c.call_line, c.relation_type) for c in fresh_report.callers
    ]


def test_cached_file_reader_preserves_path_traversal_and_missing_file_errors(
    tmp_path: Path,
) -> None:
    """Cached line reader rejects traversal with ValueError and matches read_file_lines errors."""
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP_SECRET\n", encoding="utf-8")
    valid = root / "src" / "ok.py"
    valid.parent.mkdir(parents=True)
    valid.write_text("line1\nline2\nline3\n", encoding="utf-8")

    cache: dict[str, list[str] | None] = {}
    resolved_root = root.resolve()

    # Path traversal must raise ValueError on every attempt
    with pytest.raises(ValueError, match="Path traversal blocked"):
        _read_file_lines_cached(resolved_root, "../secret.txt", 1, 1, cache)
    with pytest.raises(ValueError, match="Path traversal blocked"):
        _read_file_lines_cached(resolved_root, "../secret.txt", 1, 1, cache)

    # Missing file must raise FileNotFoundError on first and cached lookup
    with pytest.raises(FileNotFoundError):
        _read_file_lines_cached(resolved_root, "src/missing.py", 1, 1, cache)
    with pytest.raises(FileNotFoundError):
        _read_file_lines_cached(resolved_root, "src/missing.py", 1, 1, cache)

    # Valid file matches read_file_lines exactly (including out-of-range clamping)
    for ln in (1, 2, 99):
        expected = read_file_lines(root, "src/ok.py", ln, ln)
        actual = _read_file_lines_cached(resolved_root, "src/ok.py", ln, ln, cache)
        assert actual == expected


def test_staged_caller_guard_shares_connection_and_file_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """get_staged_caller_guard shares 1 connection and 1 file cache across modified symbols."""
    db, root = _build_multi_caller_workspace(tmp_path)

    # Diff touches both shared_fn (L1-3) and other_fn (L5-6) in src/core.py
    mock_diff = (
        "diff --git a/src/core.py b/src/core.py\n"
        "--- a/src/core.py\n"
        "+++ b/src/core.py\n"
        "@@ -1,6 +1,6 @@\n"
    )

    read_paths: list[Path] = []
    orig_read_text = Path.read_text

    def tracked_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        read_paths.append(self.resolve())
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", tracked_read_text)

    conns, reports = _count_connects(
        monkeypatch,
        lambda: CallerGuardService.get_staged_caller_guard(db, root, diff_text=mock_diff),
    )
    assert conns == 1
    assert len(reports) == 2
    assert {r.symbol for r in reports} == {"shared_fn", "other_fn"}
    # Both symbols are called by the same 5 caller_*.py files (+ routes.py for shared_fn) = 6 reads
    assert len(read_paths) == 6
    assert len(set(read_paths)) == 6


def test_diagnose_symbol_single_connection_zero_snippet_reads_and_exact_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """diagnose_symbol opens 1 connection, skips call-snippet reads, and preserves all fields."""
    db, root = _build_multi_caller_workspace(tmp_path)

    # Track file reads during diagnose_symbol
    read_paths: list[Path] = []
    orig_read_text = Path.read_text

    def tracked_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        read_paths.append(self.resolve())
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", tracked_read_text)

    conns, report = _count_connects(
        monkeypatch,
        lambda: DiagnoseService.diagnose_symbol(db, root, "shared_fn", max_depth=2),
    )

    assert conns == 1
    assert report.found is True
    assert report.symbol == "shared_fn"
    assert report.file_path == "src/core.py"

    # Only the target file (src/core.py) is read for code_slice; 0 caller files are read
    assert read_paths == [(root / "src" / "core.py").resolve()]

    # Verify exact domain semantics:
    # - callers includes calls (40) + routes (1) = 41
    assert len(report.callers) == 41
    # - L1_direct blast_radius is calls-only (40, excluding route_handler)
    assert len(report.blast_radius["L1_direct"]) == 40
    assert "route_handler" not in report.blast_radius["L1_direct"]
    # - L2_secondary blast_radius includes top_entry (calls caller_0_0)
    assert report.blast_radius["L2_secondary"] == ["top_entry"]
    # - exercising_tests includes test_shared_ref (all-relation query catches `references`)
    assert report.exercising_tests == ["test_shared_ref (src/test_core.py)"]

    # Compare against baseline behavior when snippets ARE fetched
    guard_with_snippets = CallerGuardService.get_caller_guard(
        db, root, "shared_fn", file_path="src/core.py", include_snippets=True
    )
    expected_callers = [
        {
            "caller_name": c.caller_name,
            "file_path": c.caller_file,
            "call_line": c.call_line,
            "relation_type": c.relation_type,
        }
        for c in guard_with_snippets.callers
    ]
    assert report.callers == expected_callers
    assert report.safety_advisory == guard_with_snippets.safety_advisory
