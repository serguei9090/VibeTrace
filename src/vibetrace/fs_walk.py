"""Shared pruned filesystem traversal helpers for VibeTrace scanners."""

from __future__ import annotations

import os
from collections.abc import Callable, Collection, Iterator
from pathlib import Path

from vibetrace.constants import IGNORED_DIRS


def iter_pruned_walk(
    root: Path,
    *,
    skip_dirs: Collection[str] | None = None,
    allow_dirs: Collection[str] | None = None,
    casefold: bool = False,
) -> Iterator[tuple[str, list[str], list[str]]]:
    """Yield ``(dirpath, dirnames, filenames)`` from ``os.walk(followlinks=False)`` with pruning.

    Ignored directory names are pruned from ``dirnames[:]`` in place before descent so
    ``os.walk`` never enters excluded subtrees.

    Args:
        root: Root directory to walk.
        skip_dirs: Directory names to prune before descending. Defaults to ``IGNORED_DIRS``.
        allow_dirs: Optional directory names to always allow even if present in ``skip_dirs``.
        casefold: When True, compare directory names case-insensitively using ``str.casefold()``.
    """
    raw_skip = IGNORED_DIRS if skip_dirs is None else skip_dirs
    raw_allow = allow_dirs or ()

    if casefold:
        effective_skip = frozenset(d.casefold() for d in raw_skip) - frozenset(
            d.casefold() for d in raw_allow
        )
    else:
        effective_skip = frozenset(raw_skip) - frozenset(raw_allow)

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if casefold:
            dirnames[:] = [d for d in dirnames if d.casefold() not in effective_skip]
        else:
            dirnames[:] = [d for d in dirnames if d not in effective_skip]
        yield dirpath, dirnames, filenames


def iter_pruned_files(
    root: Path,
    *,
    skip_dirs: Collection[str] | None = None,
    allow_dirs: Collection[str] | None = None,
    casefold: bool = False,
    name_predicate: Callable[[str], bool] | None = None,
) -> Iterator[Path]:
    """Yield files under ``root`` using ``os.walk(followlinks=False)``, pruning ignored dirs.

    Args:
        root: Root directory to walk.
        skip_dirs: Directory names to prune before descending. Defaults to ``IGNORED_DIRS``.
        allow_dirs: Optional directory names to always allow even if present in ``skip_dirs``.
        casefold: When True, compare directory names case-insensitively using ``str.casefold()``.
        name_predicate: Optional filename predicate applied before constructing ``Path`` objects.

    Yields:
        ``Path`` objects for each matching file discovered under non-pruned directories.
    """
    for dirpath, _dirnames, filenames in iter_pruned_walk(
        root,
        skip_dirs=skip_dirs,
        allow_dirs=allow_dirs,
        casefold=casefold,
    ):
        for filename in filenames:
            if name_predicate is None or name_predicate(filename):
                yield Path(dirpath, filename)
