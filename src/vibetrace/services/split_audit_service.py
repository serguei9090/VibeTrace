"""Service for detecting, hashing, and triaging architectural execution splits."""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from vibetrace.indexer.db import IndexerDB


class BranchDetail(BaseModel):
    """Detailed target of an outgoing execution branch."""

    target_name: str
    target_file: str
    relation_type: str
    call_line: int | None = None


class ArchitecturalSplit(BaseModel):
    """Represents a cross-module execution bifurcation in the codebase."""

    node_id: str
    symbol: str
    qualified_name: str
    file_path: str
    start_line: int
    end_line: int
    code_hash: str
    branches_count: int
    branches: list[BranchDetail] = Field(default_factory=list)
    status: str = "NEW_UNAPPROVED"  # APPROVED | MODIFIED_CODE | NEW_UNAPPROVED | RISK
    baseline_hash: str | None = None
    rationale: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None


class OversizedFileSplit(BaseModel):
    """File exceeding configured max_lines or hard ceiling (max_lines + margin)."""

    file_path: str
    line_count: int
    max_lines: int
    margin: int
    ceiling: int
    status: str  # "MARGIN_WARNING" | "MONOLITH"
    symbols: list[str] = Field(default_factory=list)


class SplitAuditReport(BaseModel):
    """Comprehensive summary of split audit results across the project."""

    total_splits: int
    approved_count: int
    modified_count: int
    new_unapproved_count: int
    max_lines: int = 600
    margin: int = 100
    splits: list[ArchitecturalSplit] = Field(default_factory=list)
    oversized_files: list[OversizedFileSplit] = Field(default_factory=list)


FileLinesCache = dict[str, list[str] | None]
_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_SQLITE_IN_CHUNK_SIZE = 500


@dataclass
class _CallerSplitAccumulator:
    """In-memory accumulator for grouping outgoing branches per caller node."""

    symbol: str
    qualified_name: str
    file_path: str
    start_line: int | None
    end_line: int | None
    distinct_targets: set[str] = field(default_factory=set)
    target_files: set[str] = field(default_factory=set)
    branches: list[BranchDetail] = field(default_factory=list)


def _normalize_rel_path(file_path: str) -> str:
    """Normalizes a relative file path to POSIX separators without leading slashes."""
    return file_path.replace("\\", "/").lstrip("/")


def _get_file_lines(
    file_path: str,
    project_root: Path,
    file_lines_cache: FileLinesCache | None = None,
    *,
    resolved_root: Path | None = None,
) -> list[str] | None:
    """Reads and caches UTF-8 source lines for a file under project_root.

    Returns None when the path escapes project_root, does not exist as a file,
    or cannot be read.
    """
    clean_path = _normalize_rel_path(file_path)
    if file_lines_cache is not None and clean_path in file_lines_cache:
        return file_lines_cache[clean_path]

    root = resolved_root if resolved_root is not None else project_root.resolve()
    try:
        abs_file = (root / clean_path).resolve()
        if not abs_file.is_relative_to(root) or not abs_file.is_file():
            lines = None
        else:
            lines = abs_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = None

    if file_lines_cache is not None:
        file_lines_cache[clean_path] = lines
    return lines


def compute_symbol_code_hash(
    file_path: str,
    start_line: int,
    end_line: int,
    project_root: Path,
    file_lines_cache: FileLinesCache | None = None,
) -> str:
    """Computes a deterministic SHA-256 hash of a function's normalized source lines."""
    lines = _get_file_lines(file_path, project_root, file_lines_cache)
    if lines is None:
        return _EMPTY_SHA256

    try:
        s = max(1, start_line)
        e = min(len(lines), end_line)
        if s > e:
            return _EMPTY_SHA256

        # Normalize lines: strip whitespace and ignore pure empty lines
        normalized = [ln.strip() for ln in lines[s - 1 : e] if ln.strip()]
        payload = "\n".join(normalized).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()
    except Exception:
        return _EMPTY_SHA256


def get_splits_toml_path(project_root: Path) -> Path:
    """Returns path to .vibetrace/splits.toml baseline file."""
    vt_dir = project_root / ".vibetrace"
    vt_dir.mkdir(parents=True, exist_ok=True)
    return vt_dir / "splits.toml"


def load_split_baseline(project_root: Path) -> dict[str, dict[str, Any]]:
    """Loads approved splits baseline from .vibetrace/splits.toml.

    Indexed by symbol and qualified_name.
    """
    path = get_splits_toml_path(project_root)
    if not path.is_file():
        return {}

    try:
        content = path.read_text(encoding="utf-8")
        data = tomllib.loads(content)
        splits_list = data.get("splits", [])
        baseline: dict[str, dict[str, Any]] = {}
        for item in splits_list:
            sym = item.get("symbol")
            fp = (item.get("file_path") or "").replace("\\", "/")
            if sym:
                if fp:
                    baseline[f"{fp}:{sym}"] = item
                    if item.get("qualified_name"):
                        baseline[f"{fp}:{item['qualified_name']}"] = item
                baseline.setdefault(sym, item)
                if item.get("qualified_name"):
                    baseline.setdefault(item["qualified_name"], item)
        return baseline
    except Exception:
        return {}


def _escape_toml_str(val: Any) -> str:
    """Escapes special characters in string values for valid TOML formatting."""
    return str(val or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def save_split_baseline(project_root: Path, splits: list[dict[str, Any]]) -> Path:
    """Writes updated splits baseline to .vibetrace/splits.toml in valid TOML format."""
    path = get_splits_toml_path(project_root)
    now_iso = datetime.now(UTC).isoformat()

    lines = [
        "# VibeTrace Architectural Splits Baseline",
        "# Auto-generated & version-controlled in Git",
        "",
        "[meta]",
        'version = "1.0.0"',
        f'updated_at = "{now_iso}"',
        f"total_records = {len(splits)}",
        "",
    ]

    for item in splits:
        lines.append("[[splits]]")
        lines.append(f'symbol = "{_escape_toml_str(item.get("symbol", ""))}"')
        lines.append(f'qualified_name = "{_escape_toml_str(item.get("qualified_name", ""))}"')
        lines.append(f'file_path = "{_escape_toml_str(item.get("file_path", ""))}"')
        lines.append(f'status = "{_escape_toml_str(item.get("status", "approved"))}"')
        lines.append(f'code_hash = "{_escape_toml_str(item.get("code_hash", ""))}"')
        lines.append(f"branches_count = {item.get('branches_count', 0)}")
        lines.append(f'rationale = "{_escape_toml_str(item.get("rationale", ""))}"')
        lines.append(f'reviewed_by = "{_escape_toml_str(item.get("reviewed_by", "developer"))}"')
        lines.append(f'reviewed_at = "{_escape_toml_str(item.get("reviewed_at", now_iso))}"')

        branch_strs = [f'"{_escape_toml_str(b)}"' for b in item.get("branches", [])]
        lines.append(f"branches = [{', '.join(branch_strs)}]")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def scan_architectural_splits(
    db: IndexerDB,
    project_root: Path,
    file_lines_cache: FileLinesCache | None = None,
    file_list: list[str] | None = None,
    symbol: str | None = None,
) -> list[ArchitecturalSplit]:
    """Scans for functions that branch across multiple modules/packages."""
    cache: FileLinesCache = file_lines_cache if file_lines_cache is not None else {}
    resolved_root = project_root.resolve()

    normalized_files: list[str] = []
    if file_list:
        normalized_files = sorted({norm for fp in file_list if (norm := _normalize_rel_path(fp))})

    symbol_clause = ""
    symbol_params: list[str] = []
    if symbol:
        symbol_clause = "\n          AND (n.name = ? OR n.qualified_name = ?)"
        symbol_params = [symbol, symbol]

    base_select = f"""
        SELECT
            n.id as node_id,
            n.name as symbol,
            n.qualified_name,
            n.file_path,
            n.start_line,
            n.end_line,
            e.to_node_id,
            target.name as target_name,
            target.file_path as target_file,
            e.relation_type,
            MIN(e.call_line) as call_line
        FROM nodes n
        JOIN edges e ON n.id = e.from_node_id
        JOIN nodes target ON e.to_node_id = target.id
        WHERE n.kind IN ('function', 'method', 'endpoint')
          AND e.relation_type IN ('calls', 'routes'){symbol_clause}
    """
    group_by = "GROUP BY n.id, e.to_node_id, e.relation_type"

    rows: list[Any] = []
    with db._get_conn() as conn:
        # Fetch outgoing call/route branches for candidate symbols
        if normalized_files:
            for idx in range(0, len(normalized_files), _SQLITE_IN_CHUNK_SIZE):
                chunk = normalized_files[idx : idx + _SQLITE_IN_CHUNK_SIZE]
                placeholders = ", ".join("?" for _ in chunk)
                query = (
                    f"{base_select}\n"
                    f"          AND n.file_path IN ({placeholders})\n"
                    f"        {group_by}"
                )
                rows.extend(conn.execute(query, [*symbol_params, *chunk]).fetchall())
        else:
            query = f"{base_select}\n        {group_by}"
            rows = conn.execute(query, symbol_params).fetchall()

    grouped: dict[str, _CallerSplitAccumulator] = {}
    for r in rows:
        source_file = r["file_path"].replace("\\", "/")
        # Exclude test files from architectural production split audit
        if (
            source_file.startswith("tests/")
            or "/tests/" in source_file
            or source_file.endswith(("_test.py", ".test.ts", ".test.tsx"))
        ):
            continue

        nid = r["node_id"]
        entry = grouped.get(nid)
        if entry is None:
            entry = _CallerSplitAccumulator(
                symbol=r["symbol"],
                qualified_name=r["qualified_name"] or r["symbol"],
                file_path=r["file_path"],
                start_line=r["start_line"],
                end_line=r["end_line"],
            )
            grouped[nid] = entry

        entry.distinct_targets.add(r["to_node_id"])
        target_file = r["target_file"]
        if target_file:
            entry.target_files.add(target_file)
        entry.branches.append(
            BranchDetail(
                target_name=r["target_name"],
                target_file=target_file or "unknown",
                relation_type=r["relation_type"],
                call_line=r["call_line"],
            )
        )

    candidates: list[tuple[int, ArchitecturalSplit]] = []
    for nid, entry in grouped.items():
        distinct_target_count = len(entry.distinct_targets)
        # A bifurcation must have at least 2 distinct targets and 2 branches
        if distinct_target_count < 2 or len(entry.branches) < 2:
            continue

        # Cross-Module filter: Must target at least 2 distinct files
        if len(entry.target_files) < 2:
            continue

        if entry.start_line is None or entry.end_line is None:
            code_hash = _EMPTY_SHA256
        else:
            code_hash = compute_symbol_code_hash(
                entry.file_path,
                entry.start_line,
                entry.end_line,
                resolved_root,
                file_lines_cache=cache,
            )

        candidates.append(
            (
                distinct_target_count,
                ArchitecturalSplit(
                    node_id=nid,
                    symbol=entry.symbol,
                    qualified_name=entry.qualified_name,
                    file_path=entry.file_path,
                    start_line=entry.start_line or 1,
                    end_line=entry.end_line or 1,
                    code_hash=code_hash,
                    branches_count=len(entry.branches),
                    branches=entry.branches,
                    status="NEW_UNAPPROVED",
                ),
            )
        )

    candidates.sort(key=lambda item: item[0], reverse=True)
    return [split for _, split in candidates]


def scan_oversized_files(
    db: IndexerDB,
    project_root: Path,
    max_lines: int,
    margin: int,
    include_tests: bool = False,
    approved_files: set[str] | None = None,
    file_lines_cache: FileLinesCache | None = None,
) -> list[OversizedFileSplit]:
    """Scan indexed files exceeding configured max_lines / (max_lines + margin)."""
    file_symbols: dict[str, list[str]] = {}
    all_files: set[str] = set()
    with db._get_conn() as conn:
        for r in conn.execute("SELECT file_path FROM indexed_files").fetchall():
            if fp := r["file_path"]:
                all_files.add(str(fp).replace("\\", "/"))
        for r in conn.execute(
            "SELECT file_path, name, kind FROM nodes "
            "WHERE file_path != 'external' ORDER BY file_path, start_line"
        ).fetchall():
            fp = str(r["file_path"]).replace("\\", "/")
            all_files.add(fp)
            if r["kind"] in ("function", "method", "class") and r["name"]:
                file_symbols.setdefault(fp, []).append(str(r["name"]))

    cache: FileLinesCache = file_lines_cache if file_lines_cache is not None else {}
    approved_set = {p.replace("\\", "/").lstrip("/") for p in (approved_files or set())}
    ceiling = max_lines + margin
    resolved_root = project_root.resolve()
    oversized: list[OversizedFileSplit] = []
    for fp in sorted(all_files):
        if not include_tests and (
            fp.startswith("tests/")
            or "/tests/" in f"/{fp}"
            or "_test." in fp
            or ".test." in fp
            or ".spec." in fp
        ):
            continue
        lines = _get_file_lines(fp, project_root, cache, resolved_root=resolved_root)
        if lines is None:
            continue
        line_count = len(lines)
        if line_count > max_lines:
            norm_fp = fp.replace("\\", "/").lstrip("/")
            if norm_fp in approved_set:
                status = "APPROVED"
            else:
                status = "MONOLITH" if line_count > ceiling else "MARGIN_WARNING"
            oversized.append(
                OversizedFileSplit(
                    file_path=fp,
                    line_count=line_count,
                    max_lines=max_lines,
                    margin=margin,
                    ceiling=ceiling,
                    status=status,
                    symbols=file_symbols.get(fp, [])[:10],
                )
            )

    oversized.sort(key=lambda item: item.line_count, reverse=True)
    return oversized


def audit_splits(
    db: IndexerDB,
    project_root: Path,
    symbol: str | None = None,
    max_lines: int | None = None,
    margin: int | None = None,
    file_list: list[str] | None = None,
    include_oversized: bool = True,
) -> SplitAuditReport:
    """Audits detected architectural splits against .vibetrace/splits.toml baseline."""
    from vibetrace.config import load_config

    cfg = load_config(project_root)
    eff_max_lines = max_lines if max_lines is not None else cfg.splits.max_lines
    eff_margin = margin if margin is not None else cfg.splits.margin
    file_lines_cache: FileLinesCache = {}

    splits = scan_architectural_splits(
        db,
        project_root,
        file_lines_cache=file_lines_cache,
        file_list=file_list,
        symbol=symbol,
    )

    baseline = load_split_baseline(project_root)

    approved = 0
    modified = 0
    new_unapproved = 0

    for s in splits:
        fp = s.file_path.replace("\\", "/")
        rec = (
            baseline.get(f"{fp}:{s.qualified_name}")
            or baseline.get(f"{fp}:{s.symbol}")
            or baseline.get(s.qualified_name)
            or baseline.get(s.symbol)
        )
        if rec:
            s.baseline_hash = rec.get("code_hash")
            s.rationale = rec.get("rationale")
            s.reviewed_by = rec.get("reviewed_by")
            s.reviewed_at = rec.get("reviewed_at")

            if s.code_hash == s.baseline_hash:
                s.status = rec.get("status", "APPROVED").upper()
                approved += 1
            else:
                s.status = "MODIFIED_CODE"
                modified += 1
        else:
            s.status = "NEW_UNAPPROVED"
            new_unapproved += 1

    oversized_files: list[OversizedFileSplit] = []
    if include_oversized and not symbol:
        approved_file_set: set[str] = set(cfg.splits.approved_files)
        for rec in baseline.values():
            if (
                isinstance(rec, dict)
                and str(rec.get("status", "")).upper() == "APPROVED"
                and rec.get("symbol") == "<file>"
                and rec.get("file_path")
            ):
                approved_file_set.add(str(rec["file_path"]))

        oversized_files = scan_oversized_files(
            db,
            project_root,
            max_lines=eff_max_lines,
            margin=eff_margin,
            include_tests=cfg.quality.include_tests,
            approved_files=approved_file_set,
            file_lines_cache=file_lines_cache,
        )

    return SplitAuditReport(
        total_splits=len(splits),
        approved_count=approved,
        modified_count=modified,
        new_unapproved_count=new_unapproved,
        max_lines=eff_max_lines,
        margin=eff_margin,
        splits=splits,
        oversized_files=oversized_files,
    )


def record_split_approval(
    project_root: Path,
    symbol: str,
    qualified_name: str,
    file_path: str,
    code_hash: str,
    branches: list[str],
    status: str = "approved",
    rationale: str = "Architectural review verified",
    reviewed_by: str = "developer",
) -> Path:
    """Records or updates a split approval record in .vibetrace/splits.toml."""
    baseline = load_split_baseline(project_root)
    now_iso = datetime.now(UTC).isoformat()

    norm_fp = file_path.replace("\\", "/")
    new_record = {
        "symbol": symbol,
        "qualified_name": qualified_name,
        "file_path": norm_fp,
        "status": status,
        "code_hash": code_hash,
        "branches_count": len(branches),
        "branches": branches,
        "rationale": rationale,
        "reviewed_by": reviewed_by,
        "reviewed_at": now_iso,
    }

    baseline[f"{norm_fp}:{qualified_name}"] = new_record
    if symbol != qualified_name:
        baseline[f"{norm_fp}:{symbol}"] = new_record
    baseline[qualified_name] = new_record
    if symbol != qualified_name:
        baseline[symbol] = new_record

    # Unique list of records by (file_path, qualified_name or symbol)
    unique_records: dict[str, dict[str, Any]] = {}
    for k, v in baseline.items():
        if ":" in k and isinstance(v, dict):
            q_or_sym = str(v.get("qualified_name") or v.get("symbol") or "").strip()
            if q_or_sym:
                v_fp = str(v.get("file_path") or "").replace("\\", "/")
                unique_records[f"{v_fp}:{q_or_sym}"] = v
    return save_split_baseline(project_root, list(unique_records.values()))
