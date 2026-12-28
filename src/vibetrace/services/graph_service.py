import os
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from vibetrace.indexer.db import IndexerDB, _clean_path
from vibetrace.services.call_tree_service import (
    CallTreeNode,
    CallTreeResult,
    build_call_tree,
    format_call_tree_md,
)
from vibetrace.services.stdlib_registry import get_python_stdlib_names, is_stdlib_import
from vibetrace.services.trace_service import (
    CalleeContract,
    CodeSliceResult,
    SplitPointInfo,
    TraceHop,
    TraceNodeInfo,
    TracePathResult,
    get_code_slice,
    get_downstream_reachable_symbols,
    notify_ui_focus,
    read_file_lines,
    trace_execution_path,
)

__all__ = [
    "CallTreeNode",
    "CallTreeResult",
    "CalleeContract",
    "CodeSliceResult",
    "GraphTraverser",
    "SplitPointInfo",
    "TraceHop",
    "TraceNodeInfo",
    "TracePathResult",
    "build_call_stack",
    "build_call_tree",
    "categorize_file_dependencies",
    "compute_impact_analysis",
    "ensure_index_fresh",
    "format_call_tree_md",
    "get_code_slice",
    "get_context_for_path",
    "get_downstream_reachable_symbols",
    "handle_error",
    "normalize_path",
    "notify_ui_focus",
    "read_file_lines",
    "safe_str",
    "trace_execution_path",
]


import time

from vibetrace.indexer.git_utils import get_git_delta, get_git_sha

_LAST_SYNC_CHECK: dict[str, float] = {}
_SYNC_CHECK_LOCK = threading.Lock()
_PROJECT_SYNC_LOCKS: dict[str, threading.Lock] = {}


def _get_project_sync_lock(project_key: str) -> threading.Lock:
    """Return a per-project lock guarding ensure_index_fresh for project_key."""
    with _SYNC_CHECK_LOCK:
        lock = _PROJECT_SYNC_LOCKS.get(project_key)
        if lock is None:
            lock = threading.Lock()
            _PROJECT_SYNC_LOCKS[project_key] = lock
        return lock


def ensure_index_fresh(
    db: IndexerDB,
    project_root: Path,
    debounce_seconds: float = 2.0,
    verbose: bool = False,
) -> bool:
    """
    Ensure the IndexerDB is synchronized with the latest working tree changes.
    Uses Git-SHA delta caching (<20ms).
    Debounced by debounce_seconds to prevent duplicate checks during burst queries.
    """
    from vibetrace.indexer.main import is_ignored_path, load_gitignore, reindex_all

    key = str(project_root.resolve())
    project_lock = _get_project_sync_lock(key)
    with project_lock:
        with _SYNC_CHECK_LOCK:
            now = time.time()
            if now - _LAST_SYNC_CHECK.get(key, 0.0) < debounce_seconds:
                return False

        def _record_sync_check() -> None:
            with _SYNC_CHECK_LOCK:
                _LAST_SYNC_CHECK[key] = time.time()

        current_sha = get_git_sha(project_root)
        last_sha = db.get_meta("last_indexed_git_sha")

        # If repository has never been indexed, perform initial indexing
        if not last_sha:
            reindex_all(db, str(project_root), verbose=verbose, project_root=project_root)
            _record_sync_check()
            return True

        # If in non-git workspace, initial indexing was already completed
        if last_sha == "non-git" and not current_sha:
            _record_sync_check()
            return False

        def _has_relevant_delta(delta_pair: tuple[set[str], set[str]]) -> bool:
            changed_paths, deleted_paths = delta_pair
            if not changed_paths and not deleted_paths:
                return False
            spec = load_gitignore(project_root)
            known_indexed = db.get_all_indexed_file_paths()
            if any(d in known_indexed for d in deleted_paths):
                return True
            return any(
                (not is_ignored_path(c, spec)) or (c in known_indexed) for c in changed_paths
            )

        # If in git repo, check for delta
        if current_sha:
            if current_sha != last_sha:
                delta = get_git_delta(project_root, last_sha)
                if delta is None or _has_relevant_delta(delta):
                    reindex_all(db, str(project_root), verbose=verbose, project_root=project_root)
                    _record_sync_check()
                    return True
            else:
                delta = get_git_delta(project_root, current_sha)
                if delta is not None and _has_relevant_delta(delta):
                    reindex_all(db, str(project_root), verbose=verbose, project_root=project_root)
                    _record_sync_check()
                    return True

        _record_sync_check()
        return False


def get_context_for_path(
    path_hint: str | None = None,
    auto_sync: bool = True,
    root_override: str | Path | None = None,
) -> tuple[IndexerDB, Path]:
    """Determine the project root and database connection for a given path."""
    if root_override:
        project_root = Path(root_override).resolve()
    else:
        env_root = os.environ.get("VIBETRACE_PROJECT_ROOT")
        if (not path_hint or path_hint == ".") and env_root and Path(env_root).is_dir():
            project_root = Path(env_root).resolve()
        else:
            if not path_hint or path_hint == ".":
                search_start = Path.cwd()
            else:
                search_start = Path(path_hint).resolve()

            search_dir = search_start if search_start.is_dir() else search_start.parent
            project_root = search_dir

            found = False
            for parent in [search_dir, *list(search_dir.parents)]:
                if (
                    (parent / ".git").exists()
                    or (parent / "pyproject.toml").exists()
                    or (parent / "package.json").exists()
                    or (parent / "Cargo.toml").exists()
                    or (parent / "go.mod").exists()
                    or (parent / ".vibetrace.toml").exists()
                    or (parent / "vibetrace.toml").exists()
                    or (parent / ".vibetrace").exists()
                    or (parent / "vibetrace_context").exists()
                ):
                    project_root = parent
                    found = True
                    break

            if not found and env_root and Path(env_root).is_dir():
                project_root = Path(env_root).resolve()

    from vibetrace.config import load_config

    cfg = load_config(project_root)
    cfg_db = (project_root / cfg.database.path).resolve()

    if (project_root / ".vibetrace" / "vibetrace.db").exists():
        db_path = project_root / ".vibetrace" / "vibetrace.db"
    elif (project_root / ".vibetrace.toml").exists() or cfg_db.exists():
        db_path = cfg_db
        db_path.parent.mkdir(parents=True, exist_ok=True)
    elif (project_root / ".vibetrace").exists() and not (
        project_root / "vibetrace_context"
    ).exists():
        context_dir = project_root / ".vibetrace"
        context_dir.mkdir(parents=True, exist_ok=True)
        db_path = context_dir / "vibetrace.db"
    else:
        context_dir = project_root / "vibetrace_context"
        context_dir.mkdir(parents=True, exist_ok=True)
        db_path = context_dir / "vibetrace.db"

    db = IndexerDB(db_path=str(db_path))
    try:
        if auto_sync and cfg.indexer.auto_sync:
            ensure_index_fresh(db, project_root, debounce_seconds=cfg.indexer.debounce_seconds)
    except Exception:
        db.close()
        raise

    return db, project_root


def normalize_path(file_path: str, project_root: Path) -> str:
    """Normalize file path relative to the identified project root."""
    try:
        # Normalize Windows backslashes upfront to maintain cross-platform behavior on Linux/macOS
        clean_input = file_path.replace("\\", "/")
        p = Path(clean_input)
        abs_root = project_root.resolve()
        if p.is_absolute():
            abs_file = p.resolve()
        elif p.exists():
            abs_file = p.resolve()
        else:
            abs_file = (abs_root / p).resolve()
        return str(abs_file.relative_to(abs_root)).replace("\\", "/")
    except (ValueError, RuntimeError):
        return str(Path(file_path).resolve()).replace("\\", "/")


def safe_str(s: str) -> str:
    """Safely format string for output, replacing emojis and box characters if needed."""
    if os.name != "nt":
        return s

    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        s.encode(encoding)
        return s
    except (UnicodeEncodeError, LookupError):
        replacements = {
            "🔄": "[CYCLE]",
            "←": "<-",
            "→": "->",
            "✅": "[OK]",
            "—": "--",
            "├──": "+--",
            "└──": "\\--",
            "│": "|",
            "─": "-",
        }
        for char, replacement in replacements.items():
            s = s.replace(char, replacement)
        return s.encode(encoding, errors="replace").decode(encoding, errors="replace")


def handle_error(e: Exception, context: str = "", verbose: bool = False) -> str:
    """Consistent error formatting across all tools."""
    from vibetrace.observability import format_error_text

    return format_error_text(e, context=context, verbose=verbose)


class GraphTraverser:
    """Traverses the call graph and builds formatted trace lines."""

    def __init__(
        self,
        db: IndexerDB,
        relation_types: tuple[str, ...] | list[str] | None = None,
    ):
        self.db = db
        self.relation_types = relation_types
        self.visited: set[str] = set()
        self.output: list[str] = []

    def _prefetch_neighbors(
        self,
        start_id: str,
        depth: int,
        max_depth: int,
        direction: Literal["up", "down"],
        ancestor_ids: set[str],
    ) -> dict[str, list[dict[str, Any]]]:
        """Prefetch neighbors in depth batches for all nodes reachable within depth..max_depth."""
        prefetched: dict[str, list[dict[str, Any]]] = {}
        if depth > max_depth or start_id in ancestor_ids or start_id in self.visited:
            return prefetched

        frontier = [start_id]
        for level in range(depth, max_depth + 1):
            to_fetch = [
                nid
                for nid in dict.fromkeys(frontier)
                if nid not in prefetched and nid not in self.visited and nid not in ancestor_ids
            ]
            if not to_fetch:
                break

            batch = self.db.get_neighbors_batch(
                to_fetch, direction, relation_types=self.relation_types
            )
            if not isinstance(batch, dict):
                batch = {
                    nid: self.db.get_neighbors(nid, direction, relation_types=self.relation_types)
                    for nid in to_fetch
                }
            prefetched.update(batch)

            if level >= max_depth:
                break

            next_frontier: list[str] = []
            for nid in to_fetch:
                for neighbor in batch.get(nid, []):
                    neighbor_id = neighbor["neighbor_id"]
                    if (
                        neighbor_id not in prefetched
                        and neighbor_id not in self.visited
                        and neighbor_id not in ancestor_ids
                    ):
                        next_frontier.append(neighbor_id)
            frontier = next_frontier

        return prefetched

    def _traverse_cached(
        self,
        current_id: str,
        depth: int,
        max_depth: int,
        direction: Literal["up", "down"],
        indent: int,
        path_stack: list[str],
        ancestor_ids: set[str],
        prefetched: dict[str, list[dict[str, Any]]],
    ) -> None:
        if depth > max_depth:
            return

        if current_id in ancestor_ids:
            msg = safe_str("🔄 [CYCLE DETECTED - circular dependency]")
            self.output.append(f"{'  ' * indent}{msg}")
            return

        if current_id in self.visited:
            msg = safe_str("↪ [already traversed in another branch]")
            self.output.append(f"{'  ' * indent}{msg}")
            return

        self.visited.add(current_id)
        next_ancestors = ancestor_ids | {current_id}

        prefix = safe_str("← called by") if direction == "up" else safe_str("→ calls")
        neighbors = prefetched.get(current_id, ())

        for n in neighbors:
            current_path = [*path_stack, n["name"]]
            breadcrumb = " > ".join(current_path)
            call_line = n.get("call_line")
            loc_suffix = f":L{call_line}" if call_line else ""

            line = (
                f"{'  ' * indent}- {prefix} `{breadcrumb}` ({n['relation_type']}) "
                f"in `{n['file_path']}{loc_suffix}`"
            )
            self.output.append(line)
            self._traverse_cached(
                n["neighbor_id"],
                depth + 1,
                max_depth,
                direction,
                indent + 1,
                current_path,
                next_ancestors,
                prefetched,
            )

    def traverse(
        self,
        current_id: str,
        depth: int,
        max_depth: int,
        direction: Literal["up", "down"],
        indent: int,
        path_stack: list[str] | None = None,
        ancestor_ids: set[str] | None = None,
    ) -> None:
        """Recursively traverse the call graph."""
        if depth > max_depth:
            return

        if path_stack is None:
            path_stack = []
        if ancestor_ids is None:
            ancestor_ids = set()

        with self.db.connection_scope():
            prefetched = self._prefetch_neighbors(
                current_id, depth, max_depth, direction, ancestor_ids
            )

        self._traverse_cached(
            current_id,
            depth,
            max_depth,
            direction,
            indent,
            path_stack,
            ancestor_ids,
            prefetched,
        )


def build_call_stack(
    db: IndexerDB,
    symbol_name: str,
    direction: Literal["up", "down", "both"] = "both",
    max_depth: int = 3,
    file_path: str | None = None,
    relation_types: tuple[str, ...] | list[str] | None = ("calls", "routes"),
) -> tuple[bool, list[str], list[dict[str, Any]]]:
    """Build call stack tracing incoming callers (up), outgoing callees (down), or both."""
    clean_sym = symbol_name.strip().removesuffix("()")
    with db.connection_scope():
        start_nodes = db.find_nodes_by_name(clean_sym, file_path)
        if not start_nodes:
            return False, [f"Node '{symbol_name}' not found in index."], []

        traverser = GraphTraverser(db, relation_types=relation_types)
        for start_node in start_nodes:
            name, kind, fp = start_node["name"], start_node["kind"], start_node["file_path"]
            traverser.output.append(f"### Trace for `{name}` ({kind}) in `{fp}`")
            if direction in ("up", "both"):
                traverser.visited.clear()
                traverser.output.append("\n**Callers (Incoming):**")
                before_len = len(traverser.output)
                traverser.traverse(
                    start_node["id"], 1, max_depth, "up", 0, path_stack=[start_node["name"]]
                )
                if len(traverser.output) == before_len:
                    traverser.output.append("  (no callers found)")

            if direction in ("down", "both"):
                traverser.visited.clear()
                traverser.output.append("\n**Callees (Outgoing):**")
                before_len = len(traverser.output)
                traverser.traverse(
                    start_node["id"], 1, max_depth, "down", 0, path_stack=[start_node["name"]]
                )
                if len(traverser.output) == before_len:
                    traverser.output.append("  (no callees found)")

        return True, traverser.output, start_nodes


def find_symbol_references(
    db: IndexerDB,
    symbol_name: str,
    file_path: str | None = None,
    kind: str | None = None,
) -> tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]:
    """Find target nodes matching symbol and their incoming references/callers."""
    clean_sym = symbol_name.strip().removesuffix("()")
    norm_file = _clean_path(file_path) if file_path else None
    targets = db.find_nodes_by_name(clean_sym, file_path=norm_file)
    if not targets:
        return False, [], []

    summaries: list[dict[str, Any]] = []
    for t in targets:
        refs = db.get_symbol_references(t["id"])
        if kind:
            refs = [r for r in refs if r.get("relation_type") == kind]
        summaries.append(
            {
                "id": t["id"],
                "name": t["name"],
                "file_path": t["file_path"],
                "start_line": t["start_line"],
                "references": refs,
            }
        )
    return True, targets, summaries


def compute_impact_analysis(
    db: IndexerDB, normalized_path: str
) -> tuple[int, dict[int, list[str]]]:
    """Compute 3-level transitive impact for changes to a file."""
    norm_p = _clean_path(normalized_path)
    with db.connection_scope():
        file_nodes = db.get_nodes_in_file(norm_p)
        if not file_nodes:
            return 0, {}

        frontier: list[tuple[str, str]] = [(n["id"], n["name"]) for n in file_nodes]
        visited = {n["id"] for n in file_nodes}

        impacts_by_level: dict[int, list[str]] = {1: [], 2: [], 3: []}
        total_impact = 0

        for depth in range(3):
            if not frontier:
                break

            dependents_map = db.get_incoming_dependents_batch([curr_id for curr_id, _ in frontier])
            if not isinstance(dependents_map, dict):
                dependents_map = {
                    curr_id: db.get_incoming_dependents(curr_id)
                    for curr_id in dict.fromkeys(cid for cid, _ in frontier)
                }
            next_frontier: list[tuple[str, str]] = []
            next_depth = depth + 1

            for curr_id, path_desc in frontier:
                for dep in dependents_map.get(curr_id, ()):
                    if dep["id"] in visited:
                        continue

                    if dep["file_path"] != norm_p:
                        entry = (
                            f"- **`{dep['name']}`** (`{dep['file_path']}`) "
                            f"depends on `{path_desc}` via `{dep['relation_type']}`"
                        )
                        impacts_by_level[next_depth].append(entry)
                        total_impact += 1

                    visited.add(dep["id"])
                    next_frontier.append((dep["id"], dep["name"]))

            frontier = next_frontier

        return total_impact, impacts_by_level


def categorize_file_dependencies(
    db: IndexerDB, normalized_path: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Categorize dependencies into internal, third-party, and standard library."""
    norm_p = _clean_path(normalized_path)
    deps = db.get_file_imports(norm_p)
    stdlib_names = get_python_stdlib_names()

    internal: list[dict[str, Any]] = []
    stdlib: list[dict[str, Any]] = []
    third_party: list[dict[str, Any]] = []

    for dep in deps:
        name = dep["name"]
        path = dep["file_path"]

        if path != "external":
            internal.append(dep)
        else:
            if is_stdlib_import(name, norm_p, stdlib_names):
                stdlib.append(dep)
            else:
                third_party.append(dep)

    return internal, third_party, stdlib


def analyze_file_dependencies(db: IndexerDB, normalized_path: str) -> dict[str, Any]:
    """Comprehensive dependency analysis: imports, dependents, and circular import loops."""
    norm_p = _clean_path(normalized_path)
    internal, third_party, stdlib = categorize_file_dependencies(db, norm_p)

    raw_dependents = db.get_file_dependents(norm_p)
    dependents_by_file: dict[str, set[str]] = {}
    for d in raw_dependents:
        dep_file = d["dependent_file"]
        sym = d.get("imported_symbol")
        if dep_file not in dependents_by_file:
            dependents_by_file[dep_file] = set()
        if sym:
            dependents_by_file[dep_file].add(sym)

    dependents: list[dict[str, Any]] = [
        {"file_path": f, "symbols": sorted(syms)} for f, syms in sorted(dependents_by_file.items())
    ]

    # Circular import detection: check if any internal dependency imports norm_p
    circular: list[dict[str, Any]] = []
    internal_files = {dep["file_path"] for dep in internal if dep["file_path"] != "external"}
    for int_f in sorted(internal_files):
        int_f_imports = db.get_file_imports(int_f)
        if any(imp["file_path"] == norm_p for imp in int_f_imports):
            circular.append(
                {
                    "target_file": int_f,
                    "message": f"Mutual import loop: `{norm_p}` <-> `{int_f}`",
                }
            )

    return {
        "file_path": norm_p,
        "internal": internal,
        "third_party": third_party,
        "stdlib": stdlib,
        "dependents": dependents,
        "circular": circular,
    }


def find_dead_symbols(
    db: IndexerDB,
    limit: int = 100,
    include_tests: bool = False,
    ignore_symbols: list[str] | None = None,
    exclude_exported: bool = False,
) -> list[dict[str, Any]]:
    """Find functions, methods, and classes with zero incoming graph edges."""
    sql = """
        SELECT n.id, n.name, n.qualified_name, n.kind, n.file_path, n.start_line, n.end_line,
               n.decorators, n.visibility
        FROM nodes n
        WHERE n.kind IN ('function', 'method', 'class')
          AND n.name NOT LIKE '\\_\\_%\\_\\_' ESCAPE '\\'
          AND n.name NOT LIKE '<anonymous%'
          AND n.name != 'main'
          AND (n.decorators IS NULL OR (
              n.decorators NOT LIKE '%tauri::command%'
              AND n.decorators NOT LIKE '%#[test]%'
              AND n.decorators NOT LIKE '%#[trait_impl]%'
              AND n.decorators NOT LIKE '%@Override%'
          ))
          AND NOT (n.name = 'run' AND REPLACE(n.file_path, '\\', '/') LIKE '%src-tauri/src/lib.rs')
          AND NOT (
              n.file_path LIKE '%.go'
              AND n.name IN (
                  'Error', 'String', 'Len', 'Less', 'Swap',
                  'Read', 'Write', 'Close', 'ServeHTTP', 'MarshalJSON', 'UnmarshalJSON'
              )
          )
          AND NOT (n.file_path LIKE '%.java' AND n.name IN ('toString', 'equals', 'hashCode'))
          AND NOT EXISTS (
              SELECT 1 FROM nodes p
              WHERE p.id = n.parent_id AND p.kind IN ('function', 'interface')
          )
          AND NOT EXISTS (
              SELECT 1 FROM edges e
              WHERE e.to_node_id = n.id
                AND e.relation_type IN ('calls', 'routes', 'references', 'inherits')
          )
        ORDER BY n.file_path, n.start_line
    """
    with db._get_conn() as conn:
        rows = conn.execute(sql).fetchall()
        # Pre-fetch Go functions that DO have incoming callers (for build-tag sibling matching)
        go_called_names: set[tuple[str, str]] = set()
        for r in conn.execute(
            """
            SELECT DISTINCT n.name, n.file_path
            FROM nodes n
            JOIN edges e ON e.to_node_id = n.id
            WHERE n.file_path LIKE '%.go'
              AND e.relation_type IN ('calls', 'references')
            """
        ).fetchall():
            pkg_dir = str(Path(str(r["file_path"]).replace("\\", "/")).parent)
            go_called_names.add((pkg_dir, str(r["name"])))

    ignore_set = set(ignore_symbols or [])
    _py_entry_decs = ("@app.", "@router.", "@mcp.tool", "@click.command", "@pytest.fixture")

    results: list[dict[str, Any]] = []
    for row in rows:
        fpath = str(row["file_path"]).replace("\\", "/")
        if not include_tests and (
            "/tests/" in f"/{fpath}"
            or fpath.startswith("tests/")
            or "/test_" in f"/{fpath}"
            or "_test." in fpath
            or ".test." in fpath
            or ".spec." in fpath
            or ".config." in fpath
        ):
            continue
        if exclude_exported and row["visibility"] == "exported":
            continue
        if row["name"] in ignore_set or row["qualified_name"] in ignore_set:
            continue
        decs = str(row["decorators"] or "")
        if decs and any(d in decs for d in _py_entry_decs):
            continue
        if fpath.endswith(".go") and (str(Path(fpath).parent), str(row["name"])) in go_called_names:
            continue
        results.append(dict(row))
        if len(results) >= limit:
            break
    return results
