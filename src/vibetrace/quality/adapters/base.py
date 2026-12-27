"""Base protocol and contracts for external linter & type-checker sub-engine adapters."""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, TypeVar

from vibetrace.quality.models import QualityFinding

DEFAULT_PROBE_CACHE_TTL_SECONDS = 300.0

_T = TypeVar("_T")
_ProbeCacheKey = tuple[type[Any], str, str, bool, bool, str, str, str]
_PROBE_CACHE_LOCK = threading.RLock()
_PROBE_CACHE: dict[_ProbeCacheKey, tuple[float, Any]] = {}


def _clone_probe_value(value: Any) -> Any:
    """Return a shallow copy for list values so callers cannot mutate cached runner commands."""
    if isinstance(value, list):
        return list(value)
    return value


def make_tool_probe_key(
    adapter_cls: type[Any],
    project_root: Path | None,
    *,
    allow_local_tools: bool,
    trusted: bool,
    probe_kind: str = "runner",
) -> _ProbeCacheKey:
    """Build a cache key for tool availability / runner discovery probes."""
    resolved_root = str(project_root.resolve(strict=False)) if project_root is not None else ""
    path_env = os.environ.get("PATH", "")
    try:
        home_dir = str(Path.home())
    except RuntimeError:
        home_dir = ""
    return (
        adapter_cls,
        probe_kind,
        resolved_root,
        bool(allow_local_tools),
        bool(trusted),
        path_env,
        sys.executable or "",
        home_dir,
    )


def get_cached_tool_probe(key: _ProbeCacheKey) -> tuple[bool, Any]:
    """Return ``(True, value)`` on a fresh cache hit, or ``(False, None)`` on miss/expiry."""
    now = time.monotonic()
    with _PROBE_CACHE_LOCK:
        entry = _PROBE_CACHE.get(key)
        if entry is None:
            return False, None
        expires_at, value = entry
        if now >= expires_at:
            _PROBE_CACHE.pop(key, None)
            return False, None
        return True, _clone_probe_value(value)


def set_cached_tool_probe(
    key: _ProbeCacheKey,
    value: Any,
    *,
    ttl_seconds: float = DEFAULT_PROBE_CACHE_TTL_SECONDS,
) -> None:
    """Store a tool probe result in the process-level TTL cache."""
    if ttl_seconds <= 0:
        return
    expires_at = time.monotonic() + ttl_seconds
    with _PROBE_CACHE_LOCK:
        _PROBE_CACHE[key] = (expires_at, _clone_probe_value(value))


def clear_tool_probe_cache() -> None:
    """Clear all entries from the process-level tool probe cache."""
    with _PROBE_CACHE_LOCK:
        _PROBE_CACHE.clear()


def cached_tool_probe(
    adapter: Any,
    project_root: Path | None,
    probe_fn: Callable[[bool], _T],
    *,
    probe_kind: str = "runner",
    ttl_seconds: float = DEFAULT_PROBE_CACHE_TTL_SECONDS,
) -> _T:
    """Execute or return a cached tool probe without bypassing trust checks.

    Always evaluates :func:`is_local_tools_allowed` before consulting the cache so
    changes to ``allow_local_tools`` or ``~/.vibetrace/trusted_repos.json`` immediately
    produce a distinct cache key and never bypass trust boundaries.
    """
    allow_local = bool(getattr(adapter, "allow_local_tools", False))
    trusted = is_local_tools_allowed(project_root, allow_local_tools=allow_local)
    key = make_tool_probe_key(
        type(adapter),
        project_root,
        allow_local_tools=allow_local,
        trusted=trusted,
        probe_kind=probe_kind,
    )
    hit, cached_value = get_cached_tool_probe(key)
    if hit:
        return cached_value  # type: ignore[return-value]

    result = probe_fn(trusted)
    set_cached_tool_probe(key, result, ttl_seconds=ttl_seconds)
    return _clone_probe_value(result)  # type: ignore[return-value]


def sanitize_cli_path_arg(path: Path | str) -> str:
    """Return a CLI-safe path string that cannot be parsed as an option flag.

    Prefixes relative paths starting with ``-`` with ``./`` so external tools
    interpret them as filesystem paths rather than CLI options.
    """
    path_str = str(path)
    if path_str.startswith("-"):
        return f"./{path_str}"
    return path_str


def sanitize_cli_path_args(
    paths: Iterable[Path | str],
    *,
    with_separator: bool = False,
) -> list[str]:
    """Sanitize a sequence of file path arguments for subprocess invocation.

    Applies :func:`sanitize_cli_path_arg` to every path and optionally prepends
    an end-of-options ``--`` delimiter when the list is non-empty.
    """
    sanitized = [sanitize_cli_path_arg(p) for p in paths]
    if with_separator and sanitized:
        return ["--", *sanitized]
    return sanitized


def normalize_finding_path(raw_path: str | Path, project_root: Path | None = None) -> str:
    """Normalize a tool-reported file path to a relative POSIX path without leading ``./``."""
    raw_str = str(raw_path).replace("\\", "/")
    if not raw_str:
        return ""

    rel_str = raw_str
    if project_root is not None:
        candidate = Path(raw_str)
        try:
            rel_str = candidate.relative_to(project_root).as_posix()
        except ValueError:
            if candidate.is_absolute():
                try:
                    rel_str = candidate.resolve().relative_to(project_root.resolve()).as_posix()
                except ValueError:
                    rel_str = raw_str
            else:
                try:
                    rel_str = (
                        (project_root / candidate)
                        .resolve()
                        .relative_to(project_root.resolve())
                        .as_posix()
                    )
                except ValueError:
                    rel_str = raw_str

    while rel_str.startswith("./"):
        rel_str = rel_str[2:]
    return rel_str


def is_path_inside_project(candidate: Path | str, project_root: Path | None) -> bool:
    """Return True if candidate (or its symlink target) resolves inside project_root."""
    if project_root is None:
        return False
    try:
        cand_path = Path(candidate)
        abs_candidate = Path(os.path.abspath(cand_path))
        abs_root = Path(os.path.abspath(project_root))
        resolved_candidate = cand_path.resolve(strict=False)
        resolved_root = project_root.resolve(strict=False)
        return (
            resolved_candidate.is_relative_to(resolved_root)
            or abs_candidate.is_relative_to(abs_root)
            or abs_candidate.is_relative_to(resolved_root)
        )
    except (OSError, ValueError):
        return False


def is_local_tools_allowed(
    project_root: Path | None,
    *,
    allow_local_tools: bool = False,
) -> bool:
    """Return True if repository-local linter binaries are explicitly trusted.

    Trust is granted only via an explicit caller opt-in (e.g. CLI --trust-local-tools)
    or the user-owned trust store under ~/.vibetrace/trusted_repos.json. Files inside
    project_root (such as .vibetrace.toml) are never consulted for trust decisions.
    """
    from vibetrace.config import is_repo_trusted

    return is_repo_trusted(project_root, trust_repo=allow_local_tools)


def resolve_binary(
    candidate: str | Path,
    project_root: Path | None,
    *,
    allow_local_tools: bool = False,
) -> str | None:
    """Resolve an executable path or command name while blocking untrusted project-local targets.

    When local tools are not allowed for project_root, rejects any candidate whose path
    or symlink target resolves inside project_root. For bare command names resolved via
    PATH, falls back to PATH entries outside project_root if the first match is inside
    project_root.
    """
    trusted = is_local_tools_allowed(project_root, allow_local_tools=allow_local_tools)

    is_explicit_path = isinstance(candidate, Path) or (
        "/" in candidate or "\\" in candidate or Path(candidate).is_absolute()
    )
    if is_explicit_path:
        path_obj = Path(candidate)
        if not path_obj.is_file():
            return None
        if not trusted and is_path_inside_project(path_obj, project_root):
            return None
        return str(path_obj)

    found = shutil.which(candidate)
    if not found:
        return None
    if trusted or not is_path_inside_project(found, project_root):
        return found

    raw_path = os.environ.get("PATH", "")
    if raw_path and project_root is not None:
        safe_entries = [
            entry
            for entry in raw_path.split(os.pathsep)
            if entry and not is_path_inside_project(entry, project_root)
        ]
        if safe_entries:
            try:
                fallback = shutil.which(candidate, path=os.pathsep.join(safe_entries))
            except TypeError:
                fallback = None
            if fallback and not is_path_inside_project(fallback, project_root):
                return fallback
    return None


class LinterSubEngine(ABC):
    """Abstract interface implemented by native toolchain adapters (Ruff, Pyright, Biome)."""

    name: str
    allow_local_tools: bool = False

    @abstractmethod
    def is_available(self, project_root: Path) -> bool:
        """Returns True if the underlying tool binary or runner is executable in the workspace."""
        ...

    @abstractmethod
    def audit_file(self, file_path: Path, project_root: Path) -> list[QualityFinding]:
        """Audits a single file and returns standardized Sonar-mapped QualityFinding records."""
        ...

    @abstractmethod
    def audit_project(
        self,
        project_root: Path,
        file_list: list[Path] | None = None,
    ) -> list[QualityFinding]:
        """Audits target files or the entire project using batch-optimized sub-processes."""
        ...


def extract_json_payload(raw: str) -> str:
    """Extracts JSON object or array substring by locating outermost braces/brackets."""
    raw_str = raw.strip()
    idx_brace = raw_str.find("{")
    idx_bracket = raw_str.find("[")

    if idx_brace == -1 and idx_bracket == -1:
        return raw_str

    if idx_brace != -1 and (idx_bracket == -1 or idx_brace < idx_bracket):
        start = idx_brace
        end = raw_str.rfind("}")
    else:
        start = idx_bracket
        end = raw_str.rfind("]")

    if start != -1 and end != -1 and end >= start:
        return raw_str[start : end + 1]
    return raw_str
