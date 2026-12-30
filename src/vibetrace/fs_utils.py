"""Shared pruned filesystem walker for deterministic, single-pass file discovery."""

from __future__ import annotations

import os
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pathspec

DEFAULT_WALK_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        ".vibetrace",
        "node_modules",
        "target",
        "dist",
        "build",
        "__pycache__",
        ".ruff_cache",
        ".pytest_cache",
        ".mypy_cache",
        ".next",
        "vendor",
    }
)


def _should_prune_dir(
    dir_name: str,
    rel_dir: str,
    skip_dirs: frozenset[str],
    ignore_spec: pathspec.PathSpec | None,
    skip_hidden_dirs: bool,
    allowed_hidden_dirs: frozenset[str],
) -> bool:
    """Return True if a directory should be pruned before descending."""
    if dir_name not in allowed_hidden_dirs:
        if dir_name in skip_dirs:
            return True
        if skip_hidden_dirs and dir_name.startswith("."):
            return True
    if ignore_spec is not None and (
        ignore_spec.match_file(rel_dir) or ignore_spec.match_file(f"{rel_dir}/")
    ):
        return True
    return False


def iter_project_files(
    project_root: Path,
    *,
    skip_dirs: Collection[str] | None = DEFAULT_WALK_SKIP_DIRS,
    ignore_spec: pathspec.PathSpec | None = None,
    allowed_hidden_dirs: Collection[str] | None = None,
    skip_hidden_dirs: bool = False,
) -> Iterator[tuple[Path, str]]:
    """Yield ``(file_path, rel_posix_path)`` pairs under ``project_root`` in a single pruned walk.

    Prunes ignored directories in-place via ``os.walk`` (``dirs[:]``) before descending and
    sorts directory and file entries for deterministic traversal order.

    Args:
        project_root: Root directory to walk.
        skip_dirs: Directory names to prune before descending. Pass ``None`` or an empty
            collection to disable name-based directory pruning.
        ignore_spec: Optional ``pathspec.PathSpec`` (e.g. from ``load_ignore_spec``) applied
            to both directories and files using forward-slash relative paths.
        allowed_hidden_dirs: Optional collection of dot-prefixed directory names (such as
            ``{".github"}`` or ``{".agents"}``) explicitly exempted from ``skip_dirs`` and
            ``skip_hidden_dirs`` pruning.
        skip_hidden_dirs: When True, prune dot-prefixed directories not listed in
            ``allowed_hidden_dirs``. Defaults to False so hidden directories like
            ``.github/workflows`` and ``.agents`` are not blindly skipped unless requested.
    """
    skip_set: frozenset[str] = (
        skip_dirs
        if isinstance(skip_dirs, frozenset)
        else (frozenset(skip_dirs) if skip_dirs is not None else frozenset())
    )
    allowed_hidden_set: frozenset[str] = (
        allowed_hidden_dirs
        if isinstance(allowed_hidden_dirs, frozenset)
        else (frozenset(allowed_hidden_dirs) if allowed_hidden_dirs is not None else frozenset())
    )

    root_str = os.fspath(project_root)

    for current_root, dirs, files in os.walk(project_root):
        rel_root = os.path.relpath(current_root, root_str)
        rel_root_str = "" if rel_root == "." else rel_root.replace("\\", "/")

        pruned_dirs = [
            d
            for d in dirs
            if not _should_prune_dir(
                d,
                f"{rel_root_str}/{d}" if rel_root_str else d,
                skip_set,
                ignore_spec,
                skip_hidden_dirs,
                allowed_hidden_set,
            )
        ]
        pruned_dirs.sort()
        dirs[:] = pruned_dirs

        if not files:
            continue

        root_path = Path(current_root)
        for filename in sorted(files):
            rel_path = f"{rel_root_str}/{filename}" if rel_root_str else filename
            if ignore_spec is not None and ignore_spec.match_file(rel_path):
                continue
            yield root_path / filename, rel_path
