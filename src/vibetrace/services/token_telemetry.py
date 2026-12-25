"""Lightweight token-savings telemetry for bounded agent outputs."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any


def estimate_tokens(text: str) -> int:
    """Estimate LLM token count using a fast zero-dependency chars // 4 heuristic."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def compute_token_savings(
    raw_file_paths: Iterable[str | Path],
    returned_text: str,
    root: Path | None = None,
) -> dict[str, Any]:
    """Compare returned text tokens against reading the referenced raw files in full."""
    seen: set[Path] = set()
    raw_chars = 0
    base = root.resolve() if root is not None else None

    for raw_path in raw_file_paths:
        if not raw_path:
            continue
        p = Path(raw_path)
        if not p.is_absolute() and base is not None:
            p = base / p
        try:
            resolved = p.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        try:
            raw_chars += resolved.stat().st_size
        except OSError:
            continue

    raw_tokens = max(0, raw_chars // 4)
    returned_tokens = estimate_tokens(returned_text)

    if raw_tokens > 0 and returned_tokens > 0:
        reduction_factor = round(raw_tokens / returned_tokens, 1)
        saved_pct = round(max(0.0, (1.0 - (returned_tokens / raw_tokens)) * 100.0), 1)
    else:
        reduction_factor = 1.0
        saved_pct = 0.0

    return {
        "raw_tokens": raw_tokens,
        "returned_tokens": returned_tokens,
        "saved_pct": saved_pct,
        "reduction_factor": reduction_factor,
        "raw_files_count": len(seen),
    }


def format_token_savings_line(telemetry: dict[str, Any]) -> str:
    """Format a compact 1-line token savings footer for CLI/Markdown outputs."""
    count = int(telemetry.get("raw_files_count", 0))
    if count <= 0 or int(telemetry.get("raw_tokens", 0)) <= 0:
        return ""
    saved_pct = float(telemetry.get("saved_pct", 0.0))
    factor = float(telemetry.get("reduction_factor", 1.0))
    noun = "file" if count == 1 else "files"
    return f"Token savings: ~{saved_pct:g}% ({factor:g}x fewer tokens vs {count} raw {noun})"
