"""Caller Guard service for pre-flight refactoring safety and blast-radius prevention."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from vibetrace.indexer.db import IndexerDB


def _read_file_lines_cached(
    resolved_root: Path,
    rel_file_path: str,
    start_line: int | None,
    end_line: int | None,
    file_lines_cache: dict[str, list[str] | None],
) -> tuple[str, int, int]:
    """Safely read a 1-indexed line slice using a request-scoped validated line cache."""
    clean_rel = rel_file_path.replace("\\", "/").lstrip("/")
    while clean_rel.startswith("./"):
        clean_rel = clean_rel[2:]

    if clean_rel in file_lines_cache:
        lines = file_lines_cache[clean_rel]
        if lines is None:
            raise FileNotFoundError(f"Source file not found: '{rel_file_path}'")
    else:
        target_file = (resolved_root / clean_rel).resolve()
        if not target_file.is_relative_to(resolved_root):
            raise ValueError(f"Path traversal blocked: '{rel_file_path}' is outside project root")
        if not target_file.is_file():
            file_lines_cache[clean_rel] = None
            raise FileNotFoundError(f"Source file not found: '{rel_file_path}'")
        lines = target_file.read_text(encoding="utf-8", errors="replace").splitlines()
        file_lines_cache[clean_rel] = lines

    total = len(lines)
    if total == 0:
        return "", 0, 0
    s_line = max(1, start_line or 1)
    e_line = min(total, end_line or total)
    if s_line > e_line and total > 0:
        s_line = min(s_line, total)
        e_line = s_line

    numbered = [f"{ln}: {lines[ln - 1]}" for ln in range(s_line, e_line + 1)]
    return "\n".join(numbered), s_line, e_line


class CallerSite(BaseModel):
    """Details of a single incoming caller invocation."""

    model_config = ConfigDict(str_strip_whitespace=True)

    caller_name: str
    caller_file: str
    call_line: int | None = None
    relation_type: str = "calls"
    signature: str | None = None
    call_snippet: str | None = None


class CallerGuardReport(BaseModel):
    """Pre-flight caller inspection report to prevent breaking sibling callers."""

    model_config = ConfigDict(str_strip_whitespace=True)

    found: bool
    symbol: str
    file_path: str | None = None
    target_line: int | None = None
    target_signature: str | None = None
    total_callers: int = 0
    risk_level: str = "LOW"
    signature_changed: bool = True
    callers: list[CallerSite] = Field(default_factory=list)
    alternative_candidates: list[str] = Field(default_factory=list)
    safety_advisory: str = ""
    _target_id: str | None = PrivateAttr(default=None)
    _incoming_neighbors: list[dict[str, Any]] = PrivateAttr(default_factory=list)


class CallerGuardService:
    """Inspects all incoming callers of a symbol before code modification."""

    @classmethod
    def get_caller_guard(
        cls,
        db: IndexerDB,
        root: Path,
        symbol_name: str,
        file_path: str | None = None,
        include_snippets: bool = True,
    ) -> CallerGuardReport:
        return cls._get_caller_guard_scoped(
            db=db,
            root=root,
            symbol_name=symbol_name,
            file_path=file_path,
            include_snippets=include_snippets,
            resolved_root=None,
            file_lines_cache=None,
        )

    @classmethod
    def _get_caller_guard_scoped(
        cls,
        db: IndexerDB,
        root: Path,
        symbol_name: str,
        file_path: str | None = None,
        include_snippets: bool = True,
        resolved_root: Path | None = None,
        file_lines_cache: dict[str, list[str] | None] | None = None,
    ) -> CallerGuardReport:
        clean_name = symbol_name.strip().removesuffix("()")
        base_root = resolved_root if resolved_root is not None else root.resolve()
        norm_file: str | None = None
        if file_path:
            p = Path(file_path)
            if not p.is_absolute():
                p = root / p
            try:
                norm_file = str(p.resolve().relative_to(base_root)).replace("\\", "/")
            except ValueError:
                norm_file = file_path.replace("\\", "/")

        with db.connection_scope():
            matches = db.find_nodes_by_name(clean_name, file_path=norm_file)
            if not matches and not norm_file:
                matches = db.search_ast_exact_or_prefix(clean_name, limit=5)

            if not matches:
                return CallerGuardReport(
                    found=False,
                    symbol=symbol_name,
                    safety_advisory=f"Symbol '{symbol_name}' was not found in the AST graph.",
                )

            # Disambiguation: rank multiple matches by incoming caller count / centrality
            alt_candidates: list[str] = []
            neighbors: list[dict[str, Any]] | None = None
            if len(matches) > 1 and not norm_file:
                neighbors_by_id = db.get_neighbors_batch(
                    [m["id"] for m in matches],
                    "up",
                    relation_types=("calls", "routes"),
                )
                candidates_with_score: list[tuple[int, dict[str, Any]]] = [
                    (len(neighbors_by_id.get(m["id"], ())), m) for m in matches
                ]
                candidates_with_score.sort(
                    key=lambda x: (x[0], x[1].get("centrality", 0.0)), reverse=True
                )
                target = candidates_with_score[0][1]
                neighbors = neighbors_by_id.get(target["id"], [])
                alt_candidates = [
                    f"{c[1]['file_path']}:L{c[1].get('start_line', 1)} ({c[0]} callers)"
                    for c in candidates_with_score[1:]
                ]
            else:
                target = matches[0]

            nid = target["id"]
            rel_file = target["file_path"]
            s_line = target.get("start_line")
            sig = target.get("signature")

            # Query incoming callers (reuse batched rows when disambiguation already fetched them)
            if neighbors is None:
                neighbors = db.get_neighbors(nid, "up", relation_types=("calls", "routes"))

        line_cache: dict[str, list[str] | None] = (
            file_lines_cache if file_lines_cache is not None else {}
        )
        caller_sites: list[CallerSite] = []
        seen_sites: set[tuple[str, str, int | None]] = set()

        for row in neighbors:
            rel = row.get("relation_type", "calls")
            if rel not in ("calls", "routes"):
                continue

            c_id = str(row.get("neighbor_id") or "")
            c_file = row.get("file_path", "")
            c_line = row.get("call_line")
            site_key = (c_id, c_file, c_line)
            if site_key in seen_sites:
                continue
            seen_sites.add(site_key)

            snippet: str | None = None
            if include_snippets and c_line and c_file:
                try:
                    snip_text, _, _ = _read_file_lines_cached(
                        base_root, c_file, c_line, c_line, line_cache
                    )
                    snippet = snip_text.strip()
                except Exception:
                    snippet = None

            caller_sites.append(
                CallerSite(
                    caller_name=row.get("name") or row.get("qualified_name") or "unknown",
                    caller_file=c_file,
                    call_line=c_line,
                    relation_type=rel,
                    signature=row.get("signature"),
                    call_snippet=snippet,
                )
            )

        # Sort callers deterministically by file and line
        caller_sites.sort(key=lambda c: (c.caller_file, c.call_line or 0))

        distinct_files = len({c.caller_file for c in caller_sites})
        if caller_sites:
            advisory = (
                f"GUARD ALERT: Modifying signature of '{clean_name}' will affect "
                f"{len(caller_sites)} call site(s) across {distinct_files} file(s). "
                f"Ensure parameters, return types, and call sites are updated synchronously."
            )
        else:
            advisory = (
                f"GUARD OK: Symbol '{clean_name}' has 0 recorded callers in this codebase. "
                "Safe for local modifications or entry-point refactoring."
            )

        if alt_candidates:
            advisory += (
                f" [Disambiguation: Selected '{rel_file}'. {len(alt_candidates)} alternate "
                f"symbol(s) found: {', '.join(alt_candidates)}]"
            )

        total = len(caller_sites)
        if total == 0:
            risk = "LOW"
        elif total <= 3:
            risk = "LOW"
        elif total <= 10:
            risk = "MEDIUM"
        else:
            risk = "HIGH"

        report = CallerGuardReport(
            found=True,
            symbol=clean_name,
            file_path=rel_file,
            target_line=s_line,
            target_signature=sig,
            total_callers=total,
            risk_level=risk,
            callers=caller_sites,
            alternative_candidates=alt_candidates,
            safety_advisory=advisory,
        )
        report._target_id = nid
        report._incoming_neighbors = neighbors
        return report

    @classmethod
    def get_staged_caller_guard(
        cls,
        db: IndexerDB,
        root: Path,
        diff_text: str | None = None,
    ) -> list[CallerGuardReport]:
        """Inspect all symbol definitions modified in staged git diff."""
        if diff_text is None:
            import subprocess

            try:
                proc = subprocess.run(
                    ["git", "diff", "--cached", "-U0"],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                diff_text = proc.stdout
            except Exception:
                diff_text = ""

        if not diff_text or not diff_text.strip():
            return []

        file_ranges = parse_git_diff_line_ranges(diff_text)
        if not file_ranges:
            return []

        reports: list[CallerGuardReport] = []
        seen_nodes: set[str] = set()
        resolved_root = root.resolve()
        file_lines_cache: dict[str, list[str] | None] = {}

        with db.connection_scope():
            for file_path, ranges in file_ranges.items():
                norm_file = file_path.replace("\\", "/")
                nodes = db.get_nodes_in_file(norm_file)
                for n in nodes:
                    nid = n["id"]
                    if nid in seen_nodes or n.get("kind") in ("module", "file"):
                        continue
                    s_line = n.get("start_line") or 1
                    e_line = n.get("end_line") or s_line
                    overlaps = any(
                        s_line <= r_end and e_line >= r_start for r_start, r_end in ranges
                    )
                    if overlaps:
                        seen_nodes.add(nid)
                        report = cls._get_caller_guard_scoped(
                            db=db,
                            root=root,
                            symbol_name=n["name"],
                            file_path=norm_file,
                            include_snippets=True,
                            resolved_root=resolved_root,
                            file_lines_cache=file_lines_cache,
                        )
                        if report.found:
                            # Check if function signature itself was modified (near start_line)
                            # vs purely internal body modification
                            sig_overlap = any(
                                r_start <= s_line <= r_end or (s_line <= r_start <= s_line + 3)
                                for r_start, r_end in ranges
                            )
                            report.signature_changed = sig_overlap
                            if not sig_overlap and report.total_callers > 0:
                                report.safety_advisory = (
                                    f"Notice: {report.total_callers} caller(s) detected, but only "
                                    "function body modified (signature intact). Non-breaking."
                                )
                            reports.append(report)

        return reports


def parse_git_diff_line_ranges(diff_text: str) -> dict[str, list[tuple[int, int]]]:
    """Parse unified git diff output into modified line ranges per file."""
    file_ranges: dict[str, list[tuple[int, int]]] = {}
    current_file: str | None = None

    for raw_line in diff_text.splitlines():
        line = raw_line.strip()
        if line.startswith("diff --git a/"):
            parts = line.split(" b/", 1)
            if len(parts) == 2:
                current_file = parts[1].strip()
        elif line.startswith("@@ ") and current_file:
            m = re.search(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            if m:
                start = int(m.group(1))
                count = int(m.group(2)) if m.group(2) else 1
                end = start + max(1, count) - 1
                file_ranges.setdefault(current_file, []).append((start, end))

    return file_ranges


def format_staged_guard_md(reports: list[CallerGuardReport]) -> str:
    """Format staged caller guard reports as markdown for git pre-commit."""
    if not reports:
        return (
            "## 🛡️ Pre-Commit Caller Guard Check\n\n"
            "No modified symbol definitions detected in staged changes."
        )

    total_callers = sum(r.total_callers for r in reports)
    files_affected = len({c.caller_file for r in reports for c in r.callers})
    lines = [
        "## 🛡️ Pre-Commit Caller Guard Check",
        (
            f"Inspected {len(reports)} modified symbol definition(s). "
            f"Total incoming callers affected: {total_callers} across {files_affected} file(s)."
        ),
        "",
    ]

    for r in reports:
        loc = f"`{r.file_path}:L{r.target_line}`" if r.file_path else ""
        icon = "⚠️" if r.total_callers > 0 else "✅"
        lines.append(f"### {icon} `{r.symbol}` ({loc})")
        lines.append(f"**Status:** {r.safety_advisory}")
        if r.callers:
            lines.append(f"**Incoming Callers ({r.total_callers}):**")
            for c in r.callers[:5]:
                ln_str = f":L{c.call_line}" if c.call_line else ""
                lines.append(f"- `{c.caller_name}` ({c.caller_file}{ln_str})")
        lines.append("")

    return "\n".join(lines).strip()


def format_caller_guard_md(report: CallerGuardReport) -> str:
    """Format CallerGuardReport as structured markdown for AI agents."""
    if not report.found:
        return f"## Caller Guard: `{report.symbol}`\n\n{report.safety_advisory}"

    lines = [f"## Caller Guard Report: `{report.symbol}`", ""]
    loc_str = f"`{report.file_path}:L{report.target_line}`" if report.file_path else ""
    sig_str = f" `{report.target_signature}`" if report.target_signature else ""
    lines.extend(
        [
            f"**Target Definition:** {loc_str}{sig_str}",
            f"**Status:** {report.safety_advisory}",
            "",
        ]
    )

    if not report.callers:
        lines.append("No active callers recorded in AST call graph.")
        return "\n".join(lines)

    lines.append(f"### Incoming Call Sites ({report.total_callers}):")
    for idx, c in enumerate(report.callers, start=1):
        ln_str = f":L{c.call_line}" if c.call_line else ""
        lines.append(f"{idx}. **`{c.caller_name}`** in `{c.caller_file}{ln_str}`")
        if c.call_snippet:
            lines.append(f"   ```text\n   {c.call_snippet}\n   ```")

    if report.alternative_candidates:
        lines.append("")
        lines.append(f"### Alternate Symbols Named `{report.symbol}`:")
        for alt in report.alternative_candidates:
            lines.append(f"- `{alt}`")

    return "\n".join(lines)
