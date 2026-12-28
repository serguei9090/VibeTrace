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
    """Verify all registered FastMCP tools are async coroutines and server.py has awaits."""
    tools = mcp._tool_manager.list_tools()
    assert len(tools) >= 39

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


@pytest.mark.asyncio
async def test_server_mcp_tools_always_close_indexer_db_on_success_and_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify all 29 server.py handlers use _managed_context and close IndexerDB on every exit."""
    import vibetrace.mcp.server as mcp_server

    server_path = Path(__file__).resolve().parents[1] / "src" / "vibetrace" / "mcp" / "server.py"
    tree = ast.parse(server_path.read_text(encoding="utf-8"))
    server_async_tools = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("vibetrace_")
    ]
    assert len(server_async_tools) == 29

    direct_context_calls: list[str] = []
    missing_managed_context: list[str] = []
    for fn in server_async_tools:
        called_names = {
            sub.func.id
            for sub in ast.walk(fn)
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
        }
        if "_get_context_for_path" in called_names or "get_context_for_path" in called_names:
            direct_context_calls.append(fn.name)
        if "_managed_context" not in called_names:
            missing_managed_context.append(fn.name)

    assert direct_context_calls == [], (
        f"Handlers bypassing _managed_context: {direct_context_calls}"
    )
    assert missing_managed_context == [], (
        f"Handlers missing _managed_context: {missing_managed_context}"
    )

    proj = tmp_path / "close_check_proj"
    proj.mkdir()
    sample_file = proj / "mod.py"
    sample_file.write_text("def hello() -> int:\n    return 1\n", encoding="utf-8")
    vt_dir = proj / ".vibetrace"
    vt_dir.mkdir()
    db_file = vt_dir / "vibetrace.db"
    seed_db = IndexerDB(str(db_file))
    try:
        reindex_all(seed_db, str(proj), verbose=False, force=True, project_root=proj, use_lsp=False)
    finally:
        seed_db.close()

    opened_dbs: list[tuple[IndexerDB, list[bool]]] = []

    def _tracked_context(
        _path_hint: str | None = None, **_kwargs: object
    ) -> tuple[IndexerDB, Path]:
        db = IndexerDB(str(db_file))
        closed_flag: list[bool] = []
        orig_close = db.close

        def _counting_close() -> None:
            closed_flag.append(True)
            orig_close()

        db.close = _counting_close  # type: ignore[method-assign]
        opened_dbs.append((db, closed_flag))
        return db, proj

    monkeypatch.setattr(mcp_server, "_get_context_for_path", _tracked_context)
    monkeypatch.setattr(mcp_server, "get_context_for_path", _tracked_context)

    # 1. Success path for _get_context_for_path, discarded-db, and get_context_for_path tools
    await mcp_server.vibetrace_get_structural_summary(
        mcp_server.StructuralSummaryInput(file_path=str(sample_file), scope_path=str(proj))
    )
    await mcp_server.vibetrace_list_doc_catalogs(mcp_server.DocCatalogsInput(scope_path=str(proj)))
    await mcp_server.vibetrace_audit_quality(
        mcp_server.AuditQualityInput(scope_path=str(proj), scan_all=True)
    )

    # 2. Exception path: force failure inside tool body after context acquisition
    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("simulated handler failure")

    from vibetrace.quality.service import QualityService

    monkeypatch.setattr(QualityService, "audit_project", staticmethod(_boom))
    err_out = await mcp_server.vibetrace_audit_quality(
        mcp_server.AuditQualityInput(scope_path=str(proj), scan_all=True)
    )
    assert "simulated handler failure" in err_out

    assert len(opened_dbs) == 4
    for idx, (_db, closed_flag) in enumerate(opened_dbs):
        assert len(closed_flag) == 1, f"IndexerDB #{idx} was not closed exactly once: {closed_flag}"


def test_get_context_for_path_closes_db_when_ensure_index_fresh_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify get_context_for_path closes its IndexerDB handle if ensure_index_fresh raises."""
    proj = tmp_path / "sync_fail_proj"
    proj.mkdir()
    (proj / ".vibetrace").mkdir()

    close_calls: list[bool] = []
    orig_close = IndexerDB.close

    def _spy_close(self: IndexerDB) -> None:
        close_calls.append(True)
        orig_close(self)

    def _boom(*_args: object, **_kwargs: object) -> bool:
        raise RuntimeError("sync exploded")

    monkeypatch.setattr(IndexerDB, "close", _spy_close)
    monkeypatch.setattr(graph_service, "ensure_index_fresh", _boom)

    with pytest.raises(RuntimeError, match="sync exploded"):
        graph_service.get_context_for_path(str(proj), auto_sync=True)

    assert len(close_calls) == 1


def test_ensure_index_fresh_per_project_lock_serializes_same_project_and_allows_parallel_projects(
    tmp_path: Path,
) -> None:
    """Verify per-project lock prevents overlapping writes even when reindex exceeds debounce."""
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()
    db_a = IndexerDB(str(proj_a / "vibetrace.db"))
    db_b = IndexerDB(str(proj_b / "vibetrace.db"))
    key_a = str(proj_a.resolve())
    key_b = str(proj_b.resolve())
    graph_service._LAST_SYNC_CHECK.pop(key_a, None)
    graph_service._LAST_SYNC_CHECK.pop(key_b, None)

    try:
        # Part 1: Same project with debounce_seconds=0.0 -> zero overlapping reindex_all writes
        active = 0
        max_active = 0
        state_lock = threading.Lock()
        start_barrier = threading.Barrier(4)

        def _non_overlapping_reindex(*_args: object, **_kwargs: object) -> dict[str, object]:
            nonlocal active, max_active
            with state_lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.03)
            with state_lock:
                active -= 1
            return {}

        def _zero_debounce_worker() -> None:
            start_barrier.wait()
            graph_service.ensure_index_fresh(db_a, proj_a, debounce_seconds=0.0, verbose=False)

        with patch("vibetrace.indexer.main.reindex_all", side_effect=_non_overlapping_reindex):
            threads = [threading.Thread(target=_zero_debounce_worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        assert max_active == 1, f"Expected serialized per-project reindex, saw {max_active} active"

        # Part 2: Reindex takes longer (60ms) than debounce_seconds (20ms) -> still only 1 reindex
        graph_service._LAST_SYNC_CHECK.pop(key_a, None)
        reindex_calls = 0
        barrier_2 = threading.Barrier(4)

        def _slow_reindex(*_args: object, **_kwargs: object) -> dict[str, object]:
            nonlocal reindex_calls
            with state_lock:
                reindex_calls += 1
            time.sleep(0.06)
            return {}

        def _short_debounce_worker() -> None:
            barrier_2.wait()
            graph_service.ensure_index_fresh(db_a, proj_a, debounce_seconds=0.05, verbose=False)

        with patch("vibetrace.indexer.main.reindex_all", side_effect=_slow_reindex):
            threads = [threading.Thread(target=_short_debounce_worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        assert reindex_calls == 1, (
            f"Expected waiting threads to observe post-reindex timestamp, got {reindex_calls} runs"
        )

        # Part 3: Two distinct projects sync concurrently (global lock would deadlock barrier)
        graph_service._LAST_SYNC_CHECK.pop(key_a, None)
        graph_service._LAST_SYNC_CHECK.pop(key_b, None)
        parallel_barrier = threading.Barrier(2)
        errors: list[BaseException] = []

        def _parallel_reindex(*_args: object, **_kwargs: object) -> dict[str, object]:
            parallel_barrier.wait(timeout=2.0)
            return {}

        def _run_proj(target_db: IndexerDB, target_root: Path) -> None:
            try:
                graph_service.ensure_index_fresh(
                    target_db, target_root, debounce_seconds=5.0, verbose=False
                )
            except BaseException as exc:  # pragma: no cover - captured for assertion
                errors.append(exc)

        with patch("vibetrace.indexer.main.reindex_all", side_effect=_parallel_reindex):
            t_a = threading.Thread(target=_run_proj, args=(db_a, proj_a))
            t_b = threading.Thread(target=_run_proj, args=(db_b, proj_b))
            t_a.start()
            t_b.start()
            t_a.join()
            t_b.join()

        assert errors == [], f"Distinct projects should sync concurrently, got errors: {errors}"
    finally:
        graph_service._LAST_SYNC_CHECK.pop(key_a, None)
        graph_service._LAST_SYNC_CHECK.pop(key_b, None)
        db_a.close()
        db_b.close()
