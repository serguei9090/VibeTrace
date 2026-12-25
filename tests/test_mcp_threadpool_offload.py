"""Tests verifying threadpool offloading and stdout safety for all 39 FastMCP tools."""

from __future__ import annotations

import asyncio
import inspect
import io
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from vibetrace.indexer.db import IndexerDB, Node
from vibetrace.indexer.main import reindex_all
from vibetrace.mcp import server as mcp_server
from vibetrace.mcp import tools_engineering, tools_project
from vibetrace.mcp.schemas import (
    AuditQualityInput,
    ReindexInput,
    ResponseFormat,
    StructuralSummaryInput,
)
from vibetrace.mcp.server import (
    mcp,
    vibetrace_audit_quality,
    vibetrace_get_structural_summary,
    vibetrace_reindex_project,
)


def test_all_39_registered_tools_are_async_and_preserve_module_exports() -> None:
    """All 39 registered FastMCP tools must be async; engineering/project exports stay sync."""
    tools = mcp._tool_manager.list_tools()
    assert len(tools) == 39

    for tool in tools:
        assert tool.is_async is True, f"Tool {tool.name} is not registered as async"
        assert inspect.iscoroutinefunction(tool.fn), f"Tool {tool.name}.fn is not async def"
        wrapped = getattr(tool.fn, "__wrapped__", None)
        assert callable(wrapped), f"Tool {tool.name} is missing __wrapped__ sync implementation"
        assert not inspect.iscoroutinefunction(wrapped), (
            f"Tool {tool.name}.__wrapped__ should be synchronous"
        )

    # Module-level exports in tools_engineering and tools_project remain synchronous.
    sync_exports = [
        tools_engineering.vibetrace_explain_dependency,
        tools_engineering.vibetrace_patch_dependency,
        tools_engineering.vibetrace_check_docs_drift,
        tools_engineering.vibetrace_diagnose_symbol,
        tools_engineering.vibetrace_dead_code,
        tools_engineering.vibetrace_audit_pr_taint,
        tools_project.vibetrace_project_status,
        tools_project.vibetrace_project_search,
        tools_project.vibetrace_project_guard,
        tools_project.vibetrace_project_links,
    ]
    for fn in sync_exports:
        assert not inspect.iscoroutinefunction(fn), f"{fn.__name__} must remain synchronous"

    # Module-level exports in server.py remain async coroutine functions.
    sync_names = {fn.__name__ for fn in sync_exports}
    server_tool_names = [t.name for t in tools if t.name not in sync_names]
    assert len(server_tool_names) == 29
    for name in server_tool_names:
        exported = getattr(mcp_server, name)
        assert inspect.iscoroutinefunction(exported), (
            f"server.{name} must remain an async coroutine function"
        )


@pytest.mark.asyncio
async def test_registered_tools_execute_on_worker_thread(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify tools from server.py, tools_engineering.py, and tools_project.py run off-loop."""
    loop_tid = threading.get_ident()
    observed_tids: dict[str, int] = {}

    # 1. server.py tool via FastMCP call_tool
    db = IndexerDB(str(tmp_path / "thread_check.db"))
    db.upsert_node(
        Node(
            id="n1",
            name="demo",
            qualified_name="demo",
            kind="function",
            file_path="demo.py",
            start_line=1,
            end_line=2,
            signature="()",
            docstring="",
        )
    )

    def _ctx(path: Any = None, auto_sync: bool = True) -> tuple[IndexerDB, Path]:
        observed_tids["server"] = threading.get_ident()
        return db, tmp_path

    monkeypatch.setattr(mcp_server, "_get_context_for_path", _ctx)
    try:
        await mcp.call_tool(
            "vibetrace_get_structural_summary",
            {"params": {"file_path": "demo.py", "scope_path": str(tmp_path)}},
        )
    finally:
        db.close()

    # 2. tools_engineering.py tool via FastMCP call_tool
    orig_resolve_root = tools_engineering._resolve_project_root

    def _spy_eng_root(scope_path: str) -> Path:
        observed_tids["engineering"] = threading.get_ident()
        return orig_resolve_root(scope_path)

    monkeypatch.setattr(tools_engineering, "_resolve_project_root", _spy_eng_root)
    await mcp.call_tool(
        "vibetrace_explain_dependency",
        {"params": {"action": "conflicts", "scope_path": str(tmp_path)}},
    )

    # 3. tools_project.py tool via FastMCP call_tool
    def _spy_proj_ws(scope_path: str) -> Any:
        observed_tids["project"] = threading.get_ident()
        raise FileNotFoundError("expected test workspace miss")

    monkeypatch.setattr(tools_project, "_resolve_workspace", _spy_proj_ws)
    await mcp.call_tool(
        "vibetrace_project_status",
        {"params": {"scope_path": str(tmp_path)}},
    )

    assert set(observed_tids.keys()) == {"server", "engineering", "project"}
    for surface, worker_tid in observed_tids.items():
        assert worker_tid != loop_tid, (
            f"{surface} tool ran on the asyncio event loop thread ({loop_tid})"
        )


@pytest.mark.asyncio
async def test_blocking_tool_does_not_stall_event_loop_or_fast_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A slow blocking audit must not stall a concurrent fast read or the 10 ms heartbeat."""
    from vibetrace.quality.service import QualityAuditReport, QualityService

    db = IndexerDB(str(tmp_path / "conc.db"))
    db.upsert_node(
        Node(
            id="f1",
            name="fast_fn",
            qualified_name="fast_fn",
            kind="function",
            file_path="fast.py",
            start_line=1,
            end_line=2,
            signature="()",
            docstring="",
        )
    )
    monkeypatch.setattr(
        mcp_server, "_get_context_for_path", lambda path=None, auto_sync=True: (db, tmp_path)
    )
    monkeypatch.setattr(
        mcp_server, "get_context_for_path", lambda path=None, auto_sync=True: (db, tmp_path)
    )

    audit_started = threading.Event()
    audit_finished_at: list[float] = []

    def _slow_audit(*args: Any, **kwargs: Any) -> QualityAuditReport:
        audit_started.set()
        time.sleep(0.25)
        audit_finished_at.append(time.perf_counter())
        return QualityAuditReport()

    monkeypatch.setattr(QualityService, "audit_project", staticmethod(_slow_audit))

    lags_ms: list[float] = []
    stop_hb = asyncio.Event()

    async def _heartbeat() -> None:
        while not stop_hb.is_set():
            t0 = time.perf_counter()
            await asyncio.sleep(0.01)
            lags_ms.append((time.perf_counter() - t0 - 0.01) * 1000.0)

    hb_task = asyncio.create_task(_heartbeat())
    try:
        audit_task = asyncio.create_task(
            vibetrace_audit_quality(
                AuditQualityInput(
                    scope_path=str(tmp_path),
                    response_format=ResponseFormat.JSON,
                )
            )
        )
        # Wait until the blocking audit is actively sleeping on its worker thread.
        while not audit_started.is_set():
            await asyncio.sleep(0.005)

        t_read_start = time.perf_counter()
        summary = await vibetrace_get_structural_summary(
            StructuralSummaryInput(file_path="fast.py", scope_path=str(tmp_path))
        )
        read_finished_at = time.perf_counter()
        read_ms = (read_finished_at - t_read_start) * 1000.0

        await audit_task
    finally:
        stop_hb.set()
        await hb_task
        db.close()

    assert "fast_fn" in summary
    assert audit_finished_at, "Slow audit did not complete"
    assert read_finished_at < audit_finished_at[0], (
        "Fast read waited for blocking audit instead of running concurrently"
    )
    assert read_ms < 150.0, f"Fast read stalled during concurrent audit ({read_ms:.1f} ms)"
    assert max(lags_ms) < 50.0, f"Event loop heartbeat lag exceeded 50 ms: {max(lags_ms):.1f} ms"


@pytest.mark.asyncio
async def test_sync_engineering_tool_does_not_stall_event_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Registered sync tools in tools_engineering must also offload off the event loop."""
    from vibetrace.security.dep_graph import DependencyGraph, DependencyGraphBuilder

    def _slow_build(root: Path) -> DependencyGraph:
        time.sleep(0.2)
        return DependencyGraph()

    monkeypatch.setattr(DependencyGraphBuilder, "build", staticmethod(_slow_build))

    lags_ms: list[float] = []
    stop_hb = asyncio.Event()

    async def _heartbeat() -> None:
        while not stop_hb.is_set():
            t0 = time.perf_counter()
            await asyncio.sleep(0.01)
            lags_ms.append((time.perf_counter() - t0 - 0.01) * 1000.0)

    hb_task = asyncio.create_task(_heartbeat())
    try:
        await mcp.call_tool(
            "vibetrace_explain_dependency",
            {"params": {"action": "conflicts", "scope_path": str(tmp_path)}},
        )
    finally:
        stop_hb.set()
        await hb_task

    assert max(lags_ms) < 50.0, f"Sync engineering tool stalled event loop by {max(lags_ms):.1f} ms"


@pytest.mark.asyncio
async def test_reindex_project_concurrent_with_stdout_has_zero_corruption(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """vibetrace_reindex_project must write diagnostics only to stderr, never mutating stdout."""
    proj = tmp_path / "proj"
    proj.mkdir()
    for i in range(6):
        (proj / f"mod_{i}.py").write_text(
            f"def fn_{i}(x: int) -> int:\n    return x + {i}\n",
            encoding="utf-8",
        )
    vt_dir = proj / ".vibetrace"
    vt_dir.mkdir()
    db = IndexerDB(str(vt_dir / "vibetrace.db"))
    monkeypatch.setattr(
        mcp_server, "_get_context_for_path", lambda path=None, auto_sync=False: (db, proj)
    )

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    stdout_lock = threading.Lock()
    monkeypatch.setattr(sys, "stdout", stdout_buf)
    monkeypatch.setattr(sys, "stderr", stderr_buf)

    stop_writer = asyncio.Event()
    frames_written = 0

    async def _jsonrpc_stdout_writer() -> None:
        nonlocal frames_written
        while not stop_writer.is_set():
            frame = json.dumps({"jsonrpc": "2.0", "id": frames_written, "result": "ok"})
            with stdout_lock:
                sys.stdout.write(frame + "\n")
                sys.stdout.flush()
            frames_written += 1
            await asyncio.sleep(0.001)

    writer_task = asyncio.create_task(_jsonrpc_stdout_writer())
    try:
        res = await vibetrace_reindex_project(
            ReindexInput(path=str(proj), force=True, use_lsp=False)
        )
    finally:
        stop_writer.set()
        await writer_task
        db.close()

    assert "Successfully reindexed" in res

    # Every line on stdout must be an intact JSON-RPC frame with zero indexer leakage.
    stdout_lines = [line for line in stdout_buf.getvalue().splitlines() if line.strip()]
    assert len(stdout_lines) == frames_written
    assert frames_written > 0
    for idx, line in enumerate(stdout_lines):
        parsed = json.loads(line)
        assert parsed == {"jsonrpc": "2.0", "id": idx, "result": "ok"}

    # Indexer diagnostic output must have gone to stderr.
    stderr_text = stderr_buf.getvalue()
    assert "Indexing" in stderr_text or "[OK] Indexed" in stderr_text


def test_reindex_all_defaults_output_stream_to_stdout_for_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """When output_stream is omitted, reindex_all writes diagnostics to sys.stdout (CLI default)."""
    proj = tmp_path / "cli_proj"
    proj.mkdir()
    (proj / "app.py").write_text("def hello() -> str:\n    return 'hi'\n", encoding="utf-8")
    db = IndexerDB(str(tmp_path / "cli.db"))
    try:
        reindex_all(db, str(proj), verbose=True, force=True, project_root=proj, use_lsp=False)
    finally:
        db.close()

    captured = capsys.readouterr()
    assert "Indexing" in captured.out or "[OK] Indexed" in captured.out
    assert captured.err == ""
