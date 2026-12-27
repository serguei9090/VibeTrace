"""Bounded thread-pool executor and offloading helpers for FastMCP tool handlers."""

from __future__ import annotations

import asyncio
import atexit
import contextvars
import functools
import os
import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from typing import Any, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

_DEFAULT_MIN_WORKERS = 4
_DEFAULT_MAX_WORKERS = 8
_MAX_CONFIGURED_WORKERS = 16

_EXECUTOR_LOCK = threading.Lock()
_EXECUTOR: ThreadPoolExecutor | None = None


def resolve_mcp_max_workers() -> int:
    """Resolve bounded worker pool size from VIBETRACE_MCP_MAX_WORKERS or CPU count."""
    raw = os.environ.get("VIBETRACE_MCP_MAX_WORKERS", "").strip()
    if raw:
        try:
            parsed = int(raw)
        except ValueError:
            parsed = 0
        if parsed > 0:
            return max(1, min(_MAX_CONFIGURED_WORKERS, parsed))
    cpu = os.cpu_count() or _DEFAULT_MIN_WORKERS
    return min(_DEFAULT_MAX_WORKERS, max(_DEFAULT_MIN_WORKERS, cpu))


def get_mcp_executor() -> ThreadPoolExecutor:
    """Return the lazily initialized bounded ThreadPoolExecutor for MCP tool calls."""
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(
                max_workers=resolve_mcp_max_workers(),
                thread_name_prefix="vibetrace-mcp-worker",
            )
        return _EXECUTOR


def shutdown_mcp_executor(wait: bool = False) -> None:
    """Shut down and clear the shared MCP ThreadPoolExecutor (if initialized)."""
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        executor = _EXECUTOR
        _EXECUTOR = None
    if executor is not None:
        executor.shutdown(wait=wait, cancel_futures=False)


atexit.register(shutdown_mcp_executor, False)


async def run_in_mcp_executor(
    func: Callable[P, R],
    /,
    *args: P.args,
    **kwargs: P.kwargs,
) -> R:
    """Run a synchronous callable on the bounded MCP thread pool without blocking the event loop."""
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()
    call = functools.partial(func, *args, **kwargs)
    return await loop.run_in_executor(get_mcp_executor(), ctx.run, call)


def offload_sync_tool(fn: Callable[P, R]) -> Callable[P, Coroutine[Any, Any, R]]:
    """Wrap a synchronous MCP tool function into an async handler offloaded to the thread pool."""

    @functools.wraps(fn)
    async def _async_tool(*args: P.args, **kwargs: P.kwargs) -> R:
        return await run_in_mcp_executor(fn, *args, **kwargs)

    return _async_tool
