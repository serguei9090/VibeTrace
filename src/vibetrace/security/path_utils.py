"""Path containment utilities for confining security scans to the project root."""

from __future__ import annotations

from pathlib import Path


def resolve_confined_path(
    project_root: Path,
    candidate: str | Path,
    *,
    label: str = "File path",
) -> Path:
    """Resolve *candidate* relative to *project_root* and verify containment.

    Normalizes Windows backslash separators before path resolution and resolves
    symlinks via :meth:`Path.resolve`. Raises :class:`ValueError` if *candidate*
    cannot be resolved safely within *project_root*.
    """
    resolved_root = project_root.resolve()
    raw = str(candidate).replace("\\", "/")
    if "\x00" in raw:
        raise ValueError(f"{label} contains invalid null byte")
    candidate_path = Path(raw)
    try:
        resolved = (
            candidate_path.resolve()
            if candidate_path.is_absolute()
            else (resolved_root / candidate_path).resolve()
        )
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"{label} could not be resolved within project root") from exc
    if not resolved.is_relative_to(resolved_root):
        raise ValueError(f"{label} escapes project root boundary")
    return resolved
