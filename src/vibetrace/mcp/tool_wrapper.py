"""Shared threadpool offloading helpers for FastMCP tool registration."""

from __future__ import annotations

import asyncio
import functools
import typing
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

P = ParamSpec("P")
R = TypeVar("R")


def offload_to_thread(fn: Callable[P, R]) -> Callable[P, Coroutine[Any, Any, R]]:
    """Wrap a synchronous function so it runs on a worker thread via ``asyncio.to_thread``.

    Preserves the wrapped function's name, docstring, signature, and resolved type
    annotations so FastMCP generates identical JSON schemas and ``typing.get_type_hints``
    works even when the source module uses ``from __future__ import annotations``.
    """

    @functools.wraps(fn)
    async def _async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return await asyncio.to_thread(fn, *args, **kwargs)

    try:
        resolved_hints = typing.get_type_hints(fn, include_extras=True)
    except Exception:
        resolved_hints = dict(getattr(fn, "__annotations__", {}))
    _async_wrapper.__annotations__ = dict(resolved_hints)

    return _async_wrapper


def register_threaded_tool(
    mcp: FastMCP,
    fn: Callable[P, R],
    *,
    name: str | None = None,
    annotations: ToolAnnotations | None = None,
) -> Callable[P, Coroutine[Any, Any, R]]:
    """Wrap a synchronous tool handler with ``offload_to_thread`` and register it on FastMCP."""
    wrapped = offload_to_thread(fn)
    mcp.tool(name=name, annotations=annotations)(wrapped)
    return wrapped


def threaded_tool(
    mcp: FastMCP,
    *,
    name: str | None = None,
    annotations: ToolAnnotations | None = None,
) -> Callable[[Callable[P, R]], Callable[P, Coroutine[Any, Any, R]]]:
    """Decorator that offloads a synchronous function to a worker thread and registers it."""

    def _decorator(fn: Callable[P, R]) -> Callable[P, Coroutine[Any, Any, R]]:
        return register_threaded_tool(mcp, fn, name=name, annotations=annotations)

    return _decorator
