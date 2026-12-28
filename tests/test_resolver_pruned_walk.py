"""Regression tests for single-pass pruned ModuleResolver walk and cached bisect lookups."""

import os
from pathlib import Path
from unittest.mock import patch

import pathspec

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.main import SKIP_DIRS as MAIN_SKIP_DIRS
from vibetrace.indexer.main import load_ignore_spec, reindex_all
from vibetrace.indexer.resolver import SKIP_DIRS as RESOLVER_SKIP_DIRS
from vibetrace.indexer.resolver import ModuleResolver
from vibetrace.indexer.watcher import CodeChangeHandler


def test_skip_dirs_aligned_between_main_and_resolver() -> None:
    """main.SKIP_DIRS and resolver.SKIP_DIRS must stay identical and include all required dirs."""
    assert MAIN_SKIP_DIRS == RESOLVER_SKIP_DIRS
    for required in (
        ".git",
        ".venv",
        ".vibetrace",
        ".ruff_cache",
        "node_modules",
        "target",
        "vendor",
        "dist",
        "build",
        "venv",
        "__pycache__",
        "vibetrace_context",
        "vibegraph_context",
    ):
        assert required in RESOLVER_SKIP_DIRS


def test_pruned_walk_excludes_vendored_build_and_dot_dirs(tmp_path: Path) -> None:
    """Files and manifests under SKIP_DIRS and dot-directories must be excluded."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def main(): pass\n", encoding="utf-8")

    ignored_dirs = [
        "node_modules/pkg",
        "target/debug",
        "vendor/github.com/ext",
        "dist",
        "build",
        "venv/lib",
        "__pycache__",
        "vibetrace_context",
        "vibegraph_context",
        ".hidden",
        ".venv/site-packages",
    ]
    for rel_dir in ignored_dirs:
        d = tmp_path / rel_dir
        d.mkdir(parents=True, exist_ok=True)
        (d / "ignored.py").write_text("x = 1\n", encoding="utf-8")
        (d / "ignored.js").write_text("export const x = 1;\n", encoding="utf-8")

    # Manifests inside pruned directories must also be ignored
    (tmp_path / "vendor" / "go.mod").write_text("module example.com/vendored\n", encoding="utf-8")
    (tmp_path / "target" / "Cargo.toml").write_text(
        '[package]\nname = "target-crate"\n', encoding="utf-8"
    )

    resolver = ModuleResolver(tmp_path)

    assert resolver.known_files == {"src/app.py"}
    assert resolver.go_modules == {}
    assert resolver.cargo_packages == {}


def test_init_invokes_os_walk_exactly_once(tmp_path: Path) -> None:
    """ModuleResolver.__init__ must consolidate manifest detection and mapping into one os.walk."""
    (tmp_path / "go.mod").write_text("module example.com/root\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "root-crate"\n', encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("pass\n", encoding="utf-8")

    real_walk = os.walk
    walk_calls = 0

    def counting_walk(*args, **kwargs):
        nonlocal walk_calls
        walk_calls += 1
        return real_walk(*args, **kwargs)

    with patch("vibetrace.indexer.resolver.os.walk", side_effect=counting_walk):
        resolver = ModuleResolver(tmp_path)

    assert walk_calls == 1
    assert resolver.go_module == "example.com/root"
    assert resolver.cargo_package == "root_crate"
    assert "src/main.py" in resolver.known_files


def test_root_manifests_remain_first_with_subprojects(tmp_path: Path) -> None:
    """Root go.mod and Cargo.toml entries must stay first in go_modules and cargo_packages."""
    (tmp_path / "go.mod").write_text("module example.com/root\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "root-pkg"\n', encoding="utf-8")

    sub_go = tmp_path / "services" / "auth"
    sub_go.mkdir(parents=True)
    (sub_go / "go.mod").write_text("module example.com/auth\n", encoding="utf-8")
    (sub_go / "handler.go").write_text("package auth\n", encoding="utf-8")

    sub_rs = tmp_path / "crates" / "worker"
    sub_rs.mkdir(parents=True)
    (sub_rs / "Cargo.toml").write_text('[package]\nname = "worker-pkg"\n', encoding="utf-8")
    (sub_rs / "src").mkdir()
    (sub_rs / "src" / "lib.rs").write_text("pub fn run() {}\n", encoding="utf-8")

    resolver = ModuleResolver(tmp_path)

    assert next(iter(resolver.go_modules.keys())) == "example.com/root"
    assert resolver.go_module == "example.com/root"
    assert resolver.go_modules["example.com/auth"] == "services/auth"

    assert next(iter(resolver.cargo_packages.keys())) == "root_pkg"
    assert resolver.cargo_package == "root_pkg"
    assert resolver.cargo_packages["worker_pkg"] == "crates/worker"


def test_ignore_spec_excludes_gitignored_dirs_and_files(tmp_path: Path) -> None:
    """Passing ignore_spec prunes gitignored directories and skips gitignored files."""
    (tmp_path / ".gitignore").write_text("generated/\n*.gen.py\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "keep.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "src" / "skip.gen.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "generated").mkdir()
    (tmp_path / "generated" / "auto.py").write_text("pass\n", encoding="utf-8")

    spec = load_ignore_spec(tmp_path)
    assert spec is not None

    resolver = ModuleResolver(tmp_path, ignore_spec=spec)
    assert resolver.known_files == {"src/keep.py"}

    # Watcher must also pass loaded gitignore_spec into its resolver
    db = IndexerDB(str(tmp_path / "test.db"))
    try:
        handler = CodeChangeHandler(db, root_path=str(tmp_path))
        assert handler.resolver.known_files == {"src/keep.py"}
    finally:
        db.close()


def test_add_file_and_remove_file_invalidate_sorted_cache(tmp_path: Path) -> None:
    """add_file and remove_file must invalidate cached sorted files and keep lookups accurate."""
    (tmp_path / "go.mod").write_text("module example.com/app\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("pass\n", encoding="utf-8")

    resolver = ModuleResolver(tmp_path)

    # Trigger lazy cache creation via unresolved prefix lookups
    assert resolver.resolve("pkg/sub", current_file="src/main.py") is None
    assert resolver.resolve("example.com/app/internal/db") is None
    assert resolver.resolve("crate/engine/core", current_file="src/lib.rs") is None
    assert resolver._sorted_known_files is not None

    # Add files dynamically and confirm cache invalidation + prefix/suffix resolution
    resolver.add_file("pkg/sub/helper.py")
    assert resolver._sorted_known_files is None
    assert resolver.resolve("pkg/sub", current_file="src/main.py") == "pkg/sub/helper.py"

    resolver.add_file("internal/db/store.go")
    assert resolver.resolve("example.com/app/internal/db") == "internal/db/store.go"

    resolver.add_file("crates/x/src/engine/core.rs")
    assert (
        resolver.resolve("crate/engine/core", current_file="crates/x/src/lib.rs")
        == "crates/x/src/engine/core.rs"
    )

    # Remove files and confirm cache invalidation + lookups return None again
    resolver.remove_file("pkg/sub/helper.py")
    assert resolver._sorted_known_files is None
    assert resolver.resolve("pkg/sub", current_file="src/main.py") is None

    resolver.remove_file("internal/db/store.go")
    assert resolver.resolve("example.com/app/internal/db") is None

    resolver.remove_file("crates/x/src/engine/core.rs")
    assert resolver.resolve("crate/engine/core", current_file="crates/x/src/lib.rs") is None


def test_reindex_all_skips_resolver_when_target_missing(tmp_path: Path) -> None:
    """reindex_all must check target_path.exists() before constructing ModuleResolver."""
    db = IndexerDB(str(tmp_path / "test.db"))
    missing = tmp_path / "does_not_exist"
    try:
        with patch("vibetrace.indexer.main.ModuleResolver") as mock_resolver:
            result = reindex_all(db, str(missing), verbose=False, project_root=tmp_path)
            mock_resolver.assert_not_called()
        assert result["files_processed"] == 0
        assert result["modified_files"] == []
    finally:
        db.close()


def test_ignore_spec_custom_pathspec_pattern(tmp_path: Path) -> None:
    """Custom pathspec rules passed directly to ModuleResolver are respected."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "sample.py").write_text("pass\n", encoding="utf-8")

    spec = pathspec.PathSpec.from_lines("gitignore", ["fixtures/"])
    resolver = ModuleResolver(tmp_path, ignore_spec=spec)
    assert resolver.known_files == {"src/a.py"}


def test_get_module_name_tie_breaking_and_src_dirs_preference(tmp_path: Path) -> None:
    """get_module_name prefers non-SRC_DIRS candidates and preserves index/fallback tie-breaking."""
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src" / "web_pkg").mkdir(parents=True)
    (tmp_path / "src" / "web_pkg" / "index.js").write_text("export default 1;\n", encoding="utf-8")
    (tmp_path / "src" / "rs_pkg").mkdir(parents=True)
    (tmp_path / "src" / "rs_pkg" / "mod.rs").write_text("pub fn f() {}\n", encoding="utf-8")

    resolver = ModuleResolver(tmp_path)

    # Both "src.pkg.app" and "pkg.app" map to "src/pkg/app.py"; non-SRC_DIRS "pkg.app" wins
    assert resolver._path_to_modules["src/pkg/app.py"] == ["src.pkg.app", "pkg.app"]
    assert resolver.get_module_name("src/pkg/app.py") == "pkg.app"
    assert resolver.get_module_name("./src/pkg/app.py") == "pkg.app"
    assert resolver.get_module_name("src\\pkg\\app.py") == "pkg.app"

    # Folder index module names take precedence over explicit index/mod suffix
    assert resolver.get_module_name("src/web_pkg/index.js") == "web_pkg"
    assert resolver.get_module_name("src/rs_pkg/mod.rs") == "rs_pkg"
    # Fallback for unmapped file path still computes canonical module name
    assert resolver.get_module_name("src/unmapped/tool.py") == "unmapped.tool"
    assert resolver.get_module_name("src/unmapped/__init__.py") == "unmapped"


def test_priority_override_updates_reverse_index_without_stale_entries(tmp_path: Path) -> None:
    """Higher-priority mappings remove overridden keys from the old path's reverse index."""
    resolver = ModuleResolver(tmp_path)

    # Root file (priority 0) added first
    resolver.add_file("pkg/shared.py")
    assert resolver.module_map["pkg.shared"] == "pkg/shared.py"
    assert resolver._path_to_modules["pkg/shared.py"] == ["pkg.shared"]

    # lib/ (priority 1) overrides root; empty root entry is removed from reverse index
    resolver.add_file("lib/pkg/shared.py")
    assert resolver.module_map["pkg.shared"] == "lib/pkg/shared.py"
    assert "pkg/shared.py" not in resolver._path_to_modules
    assert resolver._path_to_modules["lib/pkg/shared.py"] == ["lib.pkg.shared", "pkg.shared"]
    assert resolver.get_module_name("lib/pkg/shared.py") == "pkg.shared"

    # src/ file (priority 2) overrides pkg.shared from lib/ file; lib/ keeps only lib.pkg.shared
    resolver.add_file("src/pkg/shared.py")
    assert resolver.module_map["pkg.shared"] == "src/pkg/shared.py"
    assert resolver._path_to_modules["lib/pkg/shared.py"] == ["lib.pkg.shared"]
    assert resolver._path_to_modules["src/pkg/shared.py"] == ["src.pkg.shared", "pkg.shared"]
    assert resolver.get_module_name("src/pkg/shared.py") == "pkg.shared"
    assert resolver.get_module_name("lib/pkg/shared.py") == "lib.pkg.shared"

    # Lower-priority python/ file (priority 1) does not override src/ file (priority 2)
    resolver.add_file("python/pkg/shared.py")
    assert resolver.module_map["pkg.shared"] == "src/pkg/shared.py"
    assert resolver._path_to_modules["python/pkg/shared.py"] == ["python.pkg.shared"]
    assert resolver.get_module_name("python/pkg/shared.py") == "python.pkg.shared"


def test_repeated_add_file_does_not_duplicate_reverse_index_entries(tmp_path: Path) -> None:
    """Repeated add_file calls for the same path must remain idempotent in _path_to_modules."""
    resolver = ModuleResolver(tmp_path)

    for _ in range(3):
        resolver.add_file("src/pkg/utils.py")
        resolver.add_file("src/pkg/__init__.py")

    assert resolver._path_to_modules["src/pkg/utils.py"] == ["src.pkg.utils", "pkg.utils"]
    assert resolver._path_to_modules["src/pkg/__init__.py"] == ["src.pkg", "pkg"]
    assert resolver.get_module_name("src/pkg/utils.py") == "pkg.utils"
    assert resolver.get_module_name("src/pkg/__init__.py") == "pkg"


def test_remove_file_clears_forward_and_reverse_mappings(tmp_path: Path) -> None:
    """remove_file deletes only the removed file's keys from module_map and _path_to_modules."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "alpha.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src" / "beta.py").write_text("y = 2\n", encoding="utf-8")

    resolver = ModuleResolver(tmp_path)
    assert resolver.module_map["alpha"] == "src/alpha.py"
    assert resolver.module_map["src.alpha"] == "src/alpha.py"
    assert "src/alpha.py" in resolver._path_to_modules

    resolver.remove_file("./src\\alpha.py")

    assert "alpha" not in resolver.module_map
    assert "src.alpha" not in resolver.module_map
    assert "src/alpha.py" not in resolver._path_to_modules
    # Unrelated file remains intact
    assert resolver.module_map["beta"] == "src/beta.py"
    assert resolver.get_module_name("src/beta.py") == "beta"
    # Removing an already-removed file is a safe no-op
    resolver.remove_file("src/alpha.py")


def test_direct_module_map_reassignment_rebuilds_reverse_index(tmp_path: Path) -> None:
    """Assigning resolver.module_map directly must immediately rebuild _path_to_modules."""
    resolver = ModuleResolver(tmp_path)
    resolver.module_map = {
        "src.utils": "src/utils.js",
        "utils": "src/utils.js",
        "dynamic": "src/dynamic.js",
    }

    assert resolver._path_to_modules == {
        "src/utils.js": ["src.utils", "utils"],
        "src/dynamic.js": ["dynamic"],
    }
    assert resolver.get_module_name("src/utils.js") == "utils"
    assert resolver.get_module_name("src/dynamic.js") == "dynamic"

    resolver.remove_file("src/utils.js")
    assert "src.utils" not in resolver.module_map
    assert "utils" not in resolver.module_map
    assert "src/utils.js" not in resolver._path_to_modules
    assert resolver.module_map == {"dynamic": "src/dynamic.js"}


def test_get_module_name_and_remove_file_do_not_scan_module_map(tmp_path: Path) -> None:
    """Regression: get_module_name and remove_file must use reverse index, not items()."""

    class NoScanDict(dict[str, str]):
        def items(self):  # type: ignore[override]
            raise AssertionError("module_map.items() must not be scanned")

    resolver = ModuleResolver(tmp_path)
    paths = [f"src/pkg_{i // 20}/mod_{i}.py" for i in range(100)]
    for p in paths:
        resolver.add_file(p)

    # Guard backing dict against linear scans via items()
    guarded = NoScanDict(resolver.module_map)
    resolver._module_map = guarded

    for i, p in enumerate(paths):
        assert resolver.get_module_name(p) == f"pkg_{i // 20}.mod_{i}"

    for p in paths:
        resolver.remove_file(p)

    assert len(resolver.module_map) == 0
    assert len(resolver._path_to_modules) == 0
