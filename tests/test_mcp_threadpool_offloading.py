"""Regression, concurrency, and event-loop responsiveness tests for MCP thread-pool offloading."""

from __future__ import annotations

import ast
import asyncio
import contextvars
import inspect
import io
import json
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.main import reindex_all
from vibetrace.mcp.executor import (
    get_mcp_executor,
    offload_sync_tool,
    resolve_mcp_max_workers,
    run_in_mcp_executor,
    shutdown_mcp_executor,
)
from vibetrace.mcp.server import mcp
from vibetrace.services import graph_service


def test_all_registered_mcp_tools_are_offloaded_coroutines() -> None:
    """Verify all 39 registered FastMCP tools are async coroutines and server.py has awaits."""
    tools = mcp._tool_manager.list_tools()
    assert len(tools) == 39

    sync_tools = [t.name for t in tools if not inspect.iscoroutinefunction(t.fn)]
    assert sync_tools == [], f"Expected all registered MCP tools to be async, found: {sync_tools}"

    server_path = Path(__file__).resolve().parents[1] / "src" / "vibetrace" / "mcp" / "server.py"
    source = server_path.read_text(encoding="utf-8")
    assert "redirect_stdout" not in source

    tree = ast.parse(source)
    server_async_tools = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("vibetrace_")
    ]
    assert len(server_async_tools) == 29

    missing_await = [
        node.name
        for node in server_async_tools
        if not any(isinstance(sub, ast.Await) for sub in ast.walk(node))
    ]
    assert missing_await == [], f"Async tool handlers missing await: {missing_await}"


def test_bounded_executor_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify VIBETRACE_MCP_MAX_WORKERS parsing, clamping, and bounded default."""
    monkeypatch.delenv("VIBETRACE_MCP_MAX_WORKERS", raising=False)
    default_workers = resolve_mcp_max_workers()
    assert 4 <= default_workers <= 8

    monkeypatch.setenv("VIBETRACE_MCP_MAX_WORKERS", "6")
    assert resolve_mcp_max_workers() == 6

    monkeypatch.setenv("VIBETRACE_MCP_MAX_WORKERS", "999")
    assert resolve_mcp_max_workers() == 16

    monkeypatch.setenv("VIBETRACE_MCP_MAX_WORKERS", "not-a-number")
    assert 4 <= resolve_mcp_max_workers() <= 8

    # Ensure executor initializes with bounded workers and cleans up cleanly
    shutdown_mcp_executor(wait=True)
    monkeypatch.setenv("VIBETRACE_MCP_MAX_WORKERS", "4")
    executor = get_mcp_executor()
    assert executor._max_workers == 4
    shutdown_mcp_executor(wait=True)


@pytest.mark.asyncio
async def test_run_in_mcp_executor_uses_worker_thread_and_preserves_contextvars() -> None:
    """Verify run_in_mcp_executor executes off the event-loop thread and copies contextvars."""
    loop_thread_id = threading.get_ident()
    ctx_var: contextvars.ContextVar[str] = contextvars.ContextVar("mcp_test_ctx", default="unset")
    token = ctx_var.set("propagated")
    try:

        def _probe() -> tuple[int, str, str]:
            return (
                threading.get_ident(),
                threading.current_thread().name,
                ctx_var.get(),
            )

        worker_tid, worker_name, observed_ctx = await run_in_mcp_executor(_probe)
        assert worker_tid != loop_thread_id
        assert worker_name.startswith("vibetrace-mcp-worker")
        assert observed_ctx == "propagated"
    finally:
        ctx_var.reset(token)


async def _run_with_heartbeat(
    tool_name: str, tool_args: dict[str, object], interval: float = 0.01
) -> tuple[int, float]:
    stop_event = asyncio.Event()
    ticks = 0
    peak_lag_ms = 0.0

    async def _heartbeat() -> None:
        nonlocal ticks, peak_lag_ms
        expected = time.perf_counter() + interval
        while not stop_event.is_set():
            await asyncio.sleep(interval)
            now = time.perf_counter()
            lag_ms = max(0.0, (now - expected) * 1000.0)
            peak_lag_ms = max(peak_lag_ms, lag_ms)
            ticks += 1
            expected = now + interval

    hb_task = asyncio.create_task(_heartbeat())
    await asyncio.sleep(0)
    await mcp.call_tool(tool_name, {"params": tool_args})
    stop_event.set()
    await hb_task
    return ticks, peak_lag_ms


@pytest.mark.asyncio
async def test_event_loop_heartbeat_does_not_stall_during_mcp_call_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Schedule a 10ms asyncio heartbeat while calling MCP tools and assert no loop stall."""
    (tmp_path / "sample.py").write_text(
        "def compute(x: int) -> int:\n    return x + 1\n",
        encoding="utf-8",
    )
    vt_dir = tmp_path / ".vibetrace"
    vt_dir.mkdir()
    db = IndexerDB(str(vt_dir / "vibetrace.db"))
    try:
        reindex_all(db, str(tmp_path), verbose=False, force=True, project_root=tmp_path)
    finally:
        db.close()

    # Inject a deterministic 250ms synchronous delay inside QualityService.audit_project
    # and find_dead_symbols to test both server.py async handlers and wrapped sync tools.
    from vibetrace.quality.service import QualityService

    orig_audit = QualityService.audit_project

    def _slow_audit(*args: object, **kwargs: object) -> object:
        time.sleep(0.25)
        return orig_audit(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(QualityService, "audit_project", staticmethod(_slow_audit))

    import vibetrace.mcp.tools_engineering as tools_eng

    orig_dead = tools_eng.find_dead_symbols

    def _slow_dead(*args: object, **kwargs: object) -> object:
        time.sleep(0.25)
        return orig_dead(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(tools_eng, "find_dead_symbols", _slow_dead)

    for tool_name, tool_args in [
        (
            "vibetrace_audit_quality",
            {"scope_path": str(tmp_path), "scan_all": True, "response_format": "json"},
        ),
        (
            "vibetrace_dead_code",
            {"scope_path": str(tmp_path), "response_format": "json"},
        ),
    ]:
        ticks, peak_lag_ms = await _run_with_heartbeat(tool_name, tool_args)
        assert ticks >= 10, f"{tool_name} starved event-loop heartbeat (ticks={ticks})"
        assert peak_lag_ms < 100.0, (
            f"{tool_name} stalled the asyncio event loop (peak_lag_ms={peak_lag_ms:.1f})"
        )


@pytest.mark.asyncio
async def test_concurrent_reindex_and_summary_leave_stdout_clean_and_unmodified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invoke vibetrace_reindex_project alongside vibetrace_get_structural_summary.

    Verifies sys.stdout receives zero indexer output and is never mutated or rebound.
    """
    proj = tmp_path / "concurrent_proj"
    proj.mkdir()
    target_file = proj / "service.py"
    target_file.write_text(
        "def alpha(x: int) -> int:\n    return x + 1\n\n"
        "def beta(y: int) -> int:\n    return alpha(y) * 2\n",
        encoding="utf-8",
    )
    vt_dir = proj / ".vibetrace"
    vt_dir.mkdir()
    db = IndexerDB(str(vt_dir / "vibetrace.db"))
    try:
        reindex_all(db, str(proj), verbose=False, force=True, project_root=proj, use_lsp=False)
    finally:
        db.close()

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout_buf)
    monkeypatch.setattr(sys, "stderr", stderr_buf)

    stdout_identities: list[bool] = []
    stop_observer = False

    async def _observe_stdout() -> None:
        while not stop_observer:
            stdout_identities.append(sys.stdout is stdout_buf)
            await asyncio.sleep(0.002)

    observer_task = asyncio.create_task(_observe_stdout())

    reindex_res, summary_res = await asyncio.gather(
        mcp.call_tool(
            "vibetrace_reindex_project",
            {"params": {"path": str(proj), "force": True, "use_lsp": False}},
        ),
        mcp.call_tool(
            "vibetrace_get_structural_summary",
            {
                "params": {
                    "file_path": str(target_file),
                    "scope_path": str(proj),
                    "response_format": "json",
                }
            },
        ),
    )

    stop_observer = True
    await observer_task

    assert sys.stdout is stdout_buf
    assert all(stdout_identities), "sys.stdout was mutated during concurrent MCP execution"
    assert stdout_buf.getvalue() == "", (
        f"Expected zero indexer output on sys.stdout, got: {stdout_buf.getvalue()!r}"
    )
    assert "Indexed" in stderr_buf.getvalue() or "Extracted" in stderr_buf.getvalue()

    reindex_text = str(reindex_res)
    assert "Successfully reindexed" in reindex_text

    # FastMCP call_tool returns a list of content blocks (or tuple of content + structured)
    summary_blocks = summary_res[0] if isinstance(summary_res, tuple) else summary_res
    summary_text = summary_blocks[0].text  # type: ignore[union-attr]
    summary_data = json.loads(summary_text)
    node_names = {n["name"] for n in summary_data["nodes"]}
    assert {"alpha", "beta"}.issubset(node_names)


def test_ensure_index_fresh_lock_prevents_duplicate_concurrent_autosync(tmp_path: Path) -> None:
    """Verify _SYNC_CHECK_LOCK prevents concurrent threads from running duplicate reindex_all."""
    proj = tmp_path / "sync_lock_proj"
    proj.mkdir()
    db = IndexerDB(str(proj / "vibetrace.db"))
    key = str(proj.resolve())
    graph_service._LAST_SYNC_CHECK.pop(key, None)

    barrier = threading.Barrier(6)
    reindex_calls = 0
    call_lock = threading.Lock()

    def _fake_reindex(*_args: object, **_kwargs: object) -> dict[str, object]:
        nonlocal reindex_calls
        with call_lock:
            reindex_calls += 1
        time.sleep(0.05)
        return {}

    results: list[bool] = []
    results_lock = threading.Lock()

    def _worker() -> None:
        barrier.wait()
        did_sync = graph_service.ensure_index_fresh(db, proj, debounce_seconds=5.0, verbose=False)
        with results_lock:
            results.append(did_sync)

    try:
        with patch("vibetrace.indexer.main.reindex_all", side_effect=_fake_reindex):
            threads = [threading.Thread(target=_worker) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        assert reindex_calls == 1, f"Expected 1 auto-sync run, got {reindex_calls}"
        assert results.count(True) == 1
        assert results.count(False) == 5
    finally:
        graph_service._LAST_SYNC_CHECK.pop(key, None)
        db.close()


def test_offload_sync_tool_preserves_metadata() -> None:
    """Verify offload_sync_tool preserves function name, docstring, and signature."""

    def sample_tool(value: int, label: str = "ok") -> str:
        """Sample docstring."""
        return f"{label}:{value}"

    wrapped = offload_sync_tool(sample_tool)
    assert inspect.iscoroutinefunction(wrapped)
    assert wrapped.__name__ == "sample_tool"
    assert wrapped.__doc__ == "Sample docstring."
    assert inspect.signature(wrapped) == inspect.signature(sample_tool)
