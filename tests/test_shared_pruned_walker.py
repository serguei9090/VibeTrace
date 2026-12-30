"""Regression tests for the shared pruned file walker and all 8 migrated callers."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

from vibetrace.docs.symbol_linker import SymbolDocLinker
from vibetrace.fs_utils import iter_project_files
from vibetrace.indexer.main import load_ignore_spec
from vibetrace.quality.adapters.golang_lint import GolangLintAdapter
from vibetrace.quality.adapters.php_stan import PhpStanAdapter
from vibetrace.quality.adapters.shellcheck import ShellCheckAdapter
from vibetrace.security.auto_patcher import check_package_reachability
from vibetrace.security.dep_graph import DependencyGraphBuilder
from vibetrace.security.iac_scanner import IacScanner
from vibetrace.security.lockfile_parser import LockfileParser

_FORBIDDEN_DIRS = (".venv", "node_modules", ".git", "target")


def _seed_forbidden_trees(root: Path, filename: str, content: str) -> None:
    """Populate nested files inside ignored directories that must never be entered."""
    for dname in _FORBIDDEN_DIRS:
        nested = root / dname / "nested" / "sub"
        nested.mkdir(parents=True, exist_ok=True)
        (nested / filename).write_text(content, encoding="utf-8")


class _WalkRecorder:
    """Wraps os.walk to count invocations and record every visited directory."""

    def __init__(self) -> None:
        self.call_count = 0
        self.visited_dirs: list[Path] = []
        self._real_walk = os.walk

    def __call__(self, top, *args, **kwargs) -> Iterator[tuple[str, list[str], list[str]]]:
        self.call_count += 1
        for current_root, dirs, files in self._real_walk(top, *args, **kwargs):
            self.visited_dirs.append(Path(current_root))
            yield current_root, dirs, files

    def assert_never_entered(
        self, project_root: Path, forbidden: tuple[str, ...] = _FORBIDDEN_DIRS
    ) -> None:
        for visited in self.visited_dirs:
            try:
                rel_parts = visited.relative_to(project_root).parts
            except ValueError:
                continue
            for bad in forbidden:
                assert bad not in rel_parts, f"Walker descended into forbidden dir {bad}: {visited}"


# ---------------------------------------------------------------------------
# Shared walker unit tests
# ---------------------------------------------------------------------------


def test_iter_project_files_prunes_skip_dirs_and_sorts_deterministically(tmp_path: Path) -> None:
    (tmp_path / "b_dir").mkdir()
    (tmp_path / "a_dir").mkdir()
    (tmp_path / "b_dir" / "z.txt").write_text("z", encoding="utf-8")
    (tmp_path / "a_dir" / "b.txt").write_text("b", encoding="utf-8")
    (tmp_path / "a_dir" / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "root.txt").write_text("r", encoding="utf-8")
    _seed_forbidden_trees(tmp_path, "ignored.txt", "nope")

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        results = list(iter_project_files(tmp_path))

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)
    rel_paths = [rel for _, rel in results]
    assert rel_paths == ["root.txt", "a_dir/a.txt", "a_dir/b.txt", "b_dir/z.txt"]
    assert all("\\" not in rel for rel in rel_paths)


def test_iter_project_files_respects_ignore_spec(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("generated/\n*.tmp\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "keep.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src" / "drop.tmp").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "generated" / "deep").mkdir(parents=True)
    (tmp_path / "generated" / "deep" / "auto.py").write_text("x = 1\n", encoding="utf-8")

    spec = load_ignore_spec(tmp_path)
    assert spec is not None

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        rels = [rel for _, rel in iter_project_files(tmp_path, ignore_spec=spec)]

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path, ("generated",))
    assert "src/keep.py" in rels
    assert "src/drop.tmp" not in rels
    assert "generated/deep/auto.py" not in rels


def test_iter_project_files_hidden_dir_controls(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (tmp_path / ".secret").mkdir()
    (tmp_path / ".secret" / "hidden.txt").write_text("shh\n", encoding="utf-8")

    # Default does NOT blindly skip dot-prefixed directories not in skip_dirs
    default_rels = [rel for _, rel in iter_project_files(tmp_path)]
    assert ".github/workflows/ci.yml" in default_rels
    assert ".secret/hidden.txt" in default_rels

    # skip_hidden_dirs=True with allowed_hidden_dirs skips .secret but traverses .github
    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        filtered_rels = [
            rel
            for _, rel in iter_project_files(
                tmp_path,
                skip_hidden_dirs=True,
                allowed_hidden_dirs=frozenset({".github"}),
            )
        ]
    assert ".github/workflows/ci.yml" in filtered_rels
    assert ".secret/hidden.txt" not in filtered_rels
    recorder.assert_never_entered(tmp_path, (".secret",))


def test_iter_project_files_missing_root_yields_nothing(tmp_path: Path) -> None:
    assert list(iter_project_files(tmp_path / "does_not_exist")) == []


# ---------------------------------------------------------------------------
# Caller regression tests
# ---------------------------------------------------------------------------


def test_lockfile_parser_single_walk_and_pruned(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("requests==2.32.3\n", encoding="utf-8")
    (tmp_path / "requirements-dev.txt").write_text("pytest==8.3.0\n", encoding="utf-8")
    (tmp_path / "go.sum").write_text(
        "github.com/pkg/errors v0.9.1 h1:abc=\n",
        encoding="utf-8",
    )
    _seed_forbidden_trees(tmp_path, "requirements.txt", "evilpkg==1.0.0\n")
    _seed_forbidden_trees(tmp_path, "Cargo.lock", '[[package]]\nname = "evil"\nversion = "1.0.0"\n')

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        pkgs = LockfileParser.parse_all_lockfiles(tmp_path)

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)
    names = {p.name for p in pkgs}
    assert {"requests", "pytest", "github.com/pkg/errors"}.issubset(names)
    assert "evilpkg" not in names
    assert "evil" not in names


def test_iac_scanner_single_walk_pruned_and_discovers_github_workflows(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    wf_dir = tmp_path / ".github" / "workflows"
    wf_dir.mkdir(parents=True)
    (wf_dir / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    k8s_dir = tmp_path / "k8s"
    k8s_dir.mkdir()
    (k8s_dir / "deploy.yaml").write_text("kind: Deployment\n", encoding="utf-8")
    _seed_forbidden_trees(tmp_path, "Dockerfile", "FROM ubuntu:latest\n")

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        found = IacScanner._discover_iac_files(tmp_path)

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)
    assert found == [".github/workflows/ci.yml", "Dockerfile", "k8s/deploy.yaml"]


def test_dep_graph_builder_single_walk_and_pruned(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "fastapi"\nversion = "0.115.0"\n',
        encoding="utf-8",
    )
    _seed_forbidden_trees(
        tmp_path,
        "uv.lock",
        '[[package]]\nname = "hiddenpkg"\nversion = "9.9.9"\n',
    )

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        graph = DependencyGraphBuilder.build(tmp_path)

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)
    assert "fastapi" in graph.nodes
    assert "hiddenpkg" not in graph.nodes


def test_symbol_doc_linker_single_walk_pruned_and_allows_navigator(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# App\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (tmp_path / "docs" / "audit.md").write_text("# Scratch\n", encoding="utf-8")

    nav_dir = tmp_path / ".agents" / "skills" / "vibetrace-navigator"
    nav_dir.mkdir(parents=True)
    (nav_dir / "SKILL.md").write_text("# Navigator\n", encoding="utf-8")

    other_agent_dir = tmp_path / ".agents" / "skills" / "other-skill"
    other_agent_dir.mkdir(parents=True)
    (other_agent_dir / "SKILL.md").write_text("# Other\n", encoding="utf-8")

    _seed_forbidden_trees(tmp_path, "ignored.md", "# Ignored\n")

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        md_files = SymbolDocLinker.find_markdown_files(tmp_path)

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)
    rels = {p.relative_to(tmp_path).as_posix() for p in md_files}
    assert rels == {
        "README.md",
        "docs/guide.md",
        ".agents/skills/vibetrace-navigator/SKILL.md",
    }


def test_auto_patcher_single_walk_pruned_and_preserves_py_ts_exclusions(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("import requests\n", encoding="utf-8")
    (tmp_path / "src" / "web.ts").write_text('import x from "requests";\n', encoding="utf-8")

    # Python-specific exclusions (must be ignored for .py, allowed for .ts)
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch" / "draft.py").write_text("import requests\n", encoding="utf-8")

    # TypeScript-specific exclusions (must be ignored for .ts)
    (tmp_path / "e2e").mkdir()
    (tmp_path / "e2e" / "spec.ts").write_text('import x from "requests";\n', encoding="utf-8")

    # Common exclusions
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text("import requests\n", encoding="utf-8")
    _seed_forbidden_trees(tmp_path, "leak.py", "import requests\n")
    _seed_forbidden_trees(tmp_path, "leak.ts", 'import x from "requests";\n')

    recorder = _WalkRecorder()
    with patch("vibetrace.fs_utils.os.walk", side_effect=recorder):
        count, files = check_package_reachability(tmp_path, "requests")

    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path, (*_FORBIDDEN_DIRS, "tests"))
    assert count >= 2
    assert files == ["src/app.py", "src/web.ts"]


def test_shellcheck_adapter_single_walk_and_pruned(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "deploy.sh").write_text(
        "#!/usr/bin/env bash\necho hi\n", encoding="utf-8"
    )
    _seed_forbidden_trees(tmp_path, "ignored.sh", "#!/usr/bin/env bash\necho no\n")

    adapter = ShellCheckAdapter()
    captured_cmd: list[str] = []

    class _FakeProc:
        stdout = "[]"
        stderr = ""
        returncode = 0

    def _fake_run(cmd, *args, **kwargs):
        captured_cmd.extend(cmd)
        return _FakeProc()

    recorder = _WalkRecorder()
    with (
        patch.object(adapter, "_find_runner", return_value=["shellcheck"]),
        patch("vibetrace.fs_utils.os.walk", side_effect=recorder),
        patch("vibetrace.quality.adapters.shellcheck.subprocess.run", side_effect=_fake_run),
    ):
        findings = adapter.audit_project(tmp_path)

    assert findings == []
    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)
    assert "scripts/deploy.sh" in captured_cmd
    assert not any("ignored.sh" in arg for arg in captured_cmd)


def test_phpstan_adapter_is_available_pruned_and_short_circuits(tmp_path: Path) -> None:
    _seed_forbidden_trees(tmp_path, "vendor.php", "<?php echo 1;\n")
    adapter = PhpStanAdapter(allow_local_tools=True)

    # Only ignored PHP files -> False, never enters forbidden dirs
    recorder = _WalkRecorder()
    with (
        patch.object(adapter, "_find_runner", return_value=["phpstan"]),
        patch.object(adapter, "_find_composer_json", return_value=None),
        patch("vibetrace.fs_utils.os.walk", side_effect=recorder),
    ):
        assert adapter.is_available(tmp_path) is False
    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)

    # Add a real PHP file -> True in a single walk
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.php").write_text("<?php echo 1;\n", encoding="utf-8")
    recorder2 = _WalkRecorder()
    with (
        patch.object(adapter, "_find_runner", return_value=["phpstan"]),
        patch.object(adapter, "_find_composer_json", return_value=None),
        patch("vibetrace.fs_utils.os.walk", side_effect=recorder2),
    ):
        assert adapter.is_available(tmp_path) is True
    assert recorder2.call_count == 1
    recorder2.assert_never_entered(tmp_path)


def test_golang_lint_adapter_is_available_pruned_and_short_circuits(tmp_path: Path) -> None:
    _seed_forbidden_trees(tmp_path, "ignored.go", "package main\n")
    adapter = GolangLintAdapter(allow_local_tools=True)

    # Only ignored Go files -> False, never enters forbidden dirs
    recorder = _WalkRecorder()
    with (
        patch.object(adapter, "_find_runner", return_value=["golangci-lint"]),
        patch.object(adapter, "_find_go_mod", return_value=None),
        patch("vibetrace.fs_utils.os.walk", side_effect=recorder),
    ):
        assert adapter.is_available(tmp_path) is False
    assert recorder.call_count == 1
    recorder.assert_never_entered(tmp_path)

    # Add a real Go file -> True in a single walk
    (tmp_path / "cmd").mkdir()
    (tmp_path / "cmd" / "main.go").write_text("package main\n", encoding="utf-8")
    recorder2 = _WalkRecorder()
    with (
        patch.object(adapter, "_find_runner", return_value=["golangci-lint"]),
        patch.object(adapter, "_find_go_mod", return_value=None),
        patch("vibetrace.fs_utils.os.walk", side_effect=recorder2),
    ):
        assert adapter.is_available(tmp_path) is True
    assert recorder2.call_count == 1
    recorder2.assert_never_entered(tmp_path)


def test_no_unpruned_project_root_rglob_in_migrated_modules() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    migrated = [
        repo_root / "src/vibetrace/security/lockfile_parser.py",
        repo_root / "src/vibetrace/security/iac_scanner.py",
        repo_root / "src/vibetrace/security/dep_graph.py",
        repo_root / "src/vibetrace/docs/symbol_linker.py",
        repo_root / "src/vibetrace/security/auto_patcher.py",
        repo_root / "src/vibetrace/quality/adapters/shellcheck.py",
        repo_root / "src/vibetrace/quality/adapters/php_stan.py",
        repo_root / "src/vibetrace/quality/adapters/golang_lint.py",
    ]
    for path in migrated:
        source = path.read_text(encoding="utf-8")
        assert "project_root.rglob(" not in source, f"Found unpruned project_root.rglob in {path}"
