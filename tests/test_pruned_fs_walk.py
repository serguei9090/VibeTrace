"""Unit and regression tests for shared pruned os.walk traversal across all 8 scanners."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.docs.symbol_linker import SymbolDocLinker
from vibetrace.fs_walk import iter_pruned_files
from vibetrace.quality.adapters.golang_lint import GolangLintAdapter
from vibetrace.quality.adapters.php_stan import PhpStanAdapter
from vibetrace.quality.adapters.shellcheck import ShellCheckAdapter
from vibetrace.security.auto_patcher import DependencyAutoPatcher, check_package_reachability
from vibetrace.security.dep_graph import DependencyGraphBuilder
from vibetrace.security.iac_scanner import IacScanner
from vibetrace.security.lockfile_parser import _LOCKFILE_HASH_CACHE, LockfileParser
from vibetrace.security.models import FindingCategory, SecurityFinding, Severity

IGNORED_SENTINELS = (".venv", "node_modules", ".git", "target")

SCANNER_MODULES = (
    "src/vibetrace/security/iac_scanner.py",
    "src/vibetrace/security/lockfile_parser.py",
    "src/vibetrace/security/dep_graph.py",
    "src/vibetrace/security/auto_patcher.py",
    "src/vibetrace/docs/symbol_linker.py",
    "src/vibetrace/quality/adapters/shellcheck.py",
    "src/vibetrace/quality/adapters/php_stan.py",
    "src/vibetrace/quality/adapters/golang_lint.py",
)


def _record_os_walk(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[int]]:
    """Wrap os.walk to record every visited directory path and call count, and forbid Path.rglob."""
    visited_dirs: list[str] = []
    call_count: list[int] = [0]
    real_walk = os.walk

    def _spied_walk(top, *args, **kwargs):
        call_count[0] += 1
        assert kwargs.get("followlinks", False) is False, "os.walk must use followlinks=False"
        for dirpath, dirnames, filenames in real_walk(top, *args, **kwargs):
            visited_dirs.append(str(dirpath))
            yield dirpath, dirnames, filenames

    def _forbid_rglob(self, pattern, *args, **kwargs):
        raise AssertionError(f"Unpruned Path.rglob({pattern!r}) called on {self}")

    monkeypatch.setattr(os, "walk", _spied_walk)
    monkeypatch.setattr(Path, "rglob", _forbid_rglob)
    return visited_dirs, call_count


def _assert_never_descended(visited_dirs: list[str], root: Path) -> None:
    """Assert os.walk never descended into any ignored sentinel directory under root."""
    for d in visited_dirs:
        rel_parts = Path(d).relative_to(root).parts
        for sentinel in IGNORED_SENTINELS:
            assert sentinel not in rel_parts, (
                f"os.walk descended into ignored directory {sentinel!r}: {d}"
            )


def _populate_ignored_traps(root: Path) -> None:
    """Create trap files inside ignored directories that must never be visited."""
    for ignored in IGNORED_SENTINELS:
        sub = root / ignored / "nested"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / "Dockerfile").write_text("FROM python:latest\n", encoding="utf-8")
        (sub / "uv.lock").write_text(
            '[[package]]\nname = "trap-pkg"\nversion = "0.0.1"\n', encoding="utf-8"
        )
        (sub / "package-lock.json").write_text(
            '{"packages": {"node_modules/trap-npm": {"version": "0.0.1"}}}',
            encoding="utf-8",
        )
        (sub / "Cargo.lock").write_text(
            '[[package]]\nname = "trap-crate"\nversion = "0.0.1"\n', encoding="utf-8"
        )
        (sub / "requirements.txt").write_text("trap-req==0.0.1\n", encoding="utf-8")
        (sub / "go.sum").write_text("github.com/trap/mod v0.0.1 h1:abc=\n", encoding="utf-8")
        (sub / "trap.py").write_text("import target_pkg\n", encoding="utf-8")
        (sub / "trap.ts").write_text('import x from "target_pkg";\n', encoding="utf-8")
        (sub / "trap.md").write_text("# Trap Doc\n", encoding="utf-8")
        (sub / "trap.sh").write_text("#!/bin/sh\necho $UNQUOTED\n", encoding="utf-8")
        (sub / "trap.php").write_text("<?php echo 1;\n", encoding="utf-8")
        (sub / "trap.go").write_text("package main\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Shared helper unit tests
# ---------------------------------------------------------------------------


def test_iter_pruned_files_defaults_and_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print(1)\n", encoding="utf-8")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")

    visited, _ = _record_os_walk(monkeypatch)
    found = {p.relative_to(tmp_path).as_posix() for p in iter_pruned_files(tmp_path)}
    assert found == {"src/main.py", ".github/workflows/ci.yml"}
    _assert_never_descended(visited, tmp_path)

    # Custom skip_dirs + allow_dirs override
    (tmp_path / "custom_skip").mkdir()
    (tmp_path / "custom_skip" / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "keep_me").mkdir()
    (tmp_path / "keep_me" / "b.txt").write_text("y", encoding="utf-8")
    found_custom = {
        p.relative_to(tmp_path).as_posix()
        for p in iter_pruned_files(
            tmp_path,
            skip_dirs={"custom_skip", "keep_me", *IGNORED_SENTINELS},
            allow_dirs={"keep_me"},
        )
    }
    assert "keep_me/b.txt" in found_custom
    assert "custom_skip/a.txt" not in found_custom


def test_iter_pruned_files_casefold_and_no_followlinks(tmp_path: Path) -> None:
    (tmp_path / "NODE_MODULES").mkdir()
    (tmp_path / "NODE_MODULES" / "x.js").write_text("", encoding="utf-8")
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "a.py").write_text("", encoding="utf-8")

    outside = tmp_path / "outside_target"
    outside.mkdir()
    (outside / "secret.py").write_text("", encoding="utf-8")
    symlink_dir = tmp_path / "ok" / "linked_dir"
    symlink_dir.symlink_to(outside, target_is_directory=True)

    found = {
        p.relative_to(tmp_path).as_posix()
        for p in iter_pruned_files(
            tmp_path, skip_dirs={"node_modules", "outside_target"}, casefold=True
        )
    }
    assert found == {"ok/a.py"}


def test_no_project_root_rglob_remains_in_target_scanners() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    for rel in SCANNER_MODULES:
        source = (repo_root / rel).read_text(encoding="utf-8")
        assert ".rglob(" not in source, f"Found unpruned .rglob( in {rel}"


# ---------------------------------------------------------------------------
# 2. Per-scanner regression & discovery tests
# ---------------------------------------------------------------------------


def test_iac_scanner_prunes_ignored_and_preserves_github_workflows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (tmp_path / "k8s").mkdir()
    (tmp_path / "k8s" / "deploy.yaml").write_text("kind: Deployment\n", encoding="utf-8")
    (tmp_path / ".next").mkdir()
    (tmp_path / ".next" / "Dockerfile").write_text("FROM alpine:latest\n", encoding="utf-8")

    visited, calls = _record_os_walk(monkeypatch)
    discovered = IacScanner._discover_iac_files(tmp_path)

    assert calls[0] == 1
    _assert_never_descended(visited, tmp_path)
    assert discovered == [".github/workflows/ci.yml", "Dockerfile", "k8s/deploy.yaml"]


def test_lockfile_parser_single_pruned_walk_preserves_order_and_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "uv-pkg"\nversion = "1.0.0"\n', encoding="utf-8"
    )
    (tmp_path / "poetry.lock").write_text(
        '[[package]]\nname = "poetry-pkg"\nversion = "2.0.0"\n', encoding="utf-8"
    )
    (tmp_path / "requirements-dev.txt").write_text("req-pkg==3.0.0\n", encoding="utf-8")
    (tmp_path / "package-lock.json").write_text(
        '{"packages": {"node_modules/npm-pkg": {"version": "4.0.0"}}}',
        encoding="utf-8",
    )
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "cargo-pkg"\nversion = "5.0.0"\n', encoding="utf-8"
    )
    (tmp_path / "go.sum").write_text("github.com/example/go-pkg v6.0.0 h1:abc=\n", encoding="utf-8")

    _LOCKFILE_HASH_CACHE.clear()
    visited, calls = _record_os_walk(monkeypatch)
    pkgs = LockfileParser.parse_all_lockfiles(tmp_path)

    assert calls[0] == 1
    _assert_never_descended(visited, tmp_path)
    names = [p.name for p in pkgs]
    assert names == [
        "uv-pkg",
        "poetry-pkg",
        "req-pkg",
        "npm-pkg",
        "cargo-pkg",
        "github.com/example/go-pkg",
    ]
    assert str(tmp_path / "uv.lock") in _LOCKFILE_HASH_CACHE


def test_dep_graph_builder_single_pruned_walk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "alpha"\nversion = "1.0.0"\n', encoding="utf-8"
    )
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "beta"\nversion = "2.0.0"\n', encoding="utf-8"
    )

    visited, calls = _record_os_walk(monkeypatch)
    graph = DependencyGraphBuilder.build(tmp_path)

    assert calls[0] == 1
    _assert_never_descended(visited, tmp_path)
    assert "alpha" in graph.nodes
    assert "beta" in graph.nodes
    assert "trap-pkg" not in graph.nodes
    assert "trap-crate" not in graph.nodes


def test_auto_patcher_reuses_walk_across_packages_and_keeps_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text("import alpha_lib\n", encoding="utf-8")
    (src / "ui.ts").write_text('import x from "beta-lib";\n', encoding="utf-8")

    # 1. Backward-compatible direct call
    visited_direct, calls_direct = _record_os_walk(monkeypatch)
    callers, ref_files = check_package_reachability(tmp_path, "alpha-lib")
    assert calls_direct[0] == 1
    _assert_never_descended(visited_direct, tmp_path)
    assert callers >= 1
    assert ref_files == ["src/app.py"]

    # 2. build_patch_plan walks only once across 3 packages
    findings = [
        SecurityFinding(
            id=f"SEC-CVE-{i}",
            rule_id=f"pypi:CVE-{i}",
            cwe_id="CWE-1395",
            category=FindingCategory.PACKAGE_CVE,
            severity=Severity.HIGH,
            title=f"Vulnerable Package: {pkg}@1.0.0",
            message="vuln",
            file_path="uv.lock",
            start_line=1,
            end_line=1,
            symbol_name=pkg,
            code_hash=f"h-{i}",
            metadata={"cve_id": f"CVE-{i}", "ecosystem": eco, "package_name": pkg},
        )
        for i, (eco, pkg) in enumerate(
            [("PyPI", "alpha-lib"), ("npm", "beta-lib"), ("PyPI", "target_pkg")]
        )
    ]

    visited_plan, calls_plan = _record_os_walk(monkeypatch)
    report = DependencyAutoPatcher.build_patch_plan(tmp_path, findings)
    assert calls_plan[0] == 1
    _assert_never_descended(visited_plan, tmp_path)

    actions = {a.package_name: a for a in report.actions}
    assert actions["alpha-lib"].action_type == "UNPATCHED_REACHABLE"
    assert actions["beta-lib"].action_type == "UNPATCHED_REACHABLE"
    # target_pkg only appears inside ignored trap dirs -> unreachable
    assert actions["target_pkg"].action_type == "UNPATCHED_UNREACHABLE"


def test_symbol_doc_linker_prunes_ignored_and_preserves_navigator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    (tmp_path / "README.md").write_text("# Root\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changes\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (tmp_path / "docs" / "audit.md").write_text("# Ignored scratch\n", encoding="utf-8")
    (tmp_path / ".agents" / "skills" / "vibetrace-navigator").mkdir(parents=True)
    (tmp_path / ".agents" / "skills" / "vibetrace-navigator" / "SKILL.md").write_text(
        "# Nav\n", encoding="utf-8"
    )
    (tmp_path / ".agents" / "other").mkdir(parents=True)
    (tmp_path / ".agents" / "other" / "ignored.md").write_text("# Other\n", encoding="utf-8")

    visited, calls = _record_os_walk(monkeypatch)
    found = sorted(
        p.relative_to(tmp_path).as_posix() for p in SymbolDocLinker.find_markdown_files(tmp_path)
    )

    assert calls[0] == 1
    _assert_never_descended(visited, tmp_path)
    assert found == [
        ".agents/skills/vibetrace-navigator/SKILL.md",
        "README.md",
        "docs/guide.md",
    ]


def test_shellcheck_adapter_prunes_ignored_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "deploy.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

    visited, calls = _record_os_walk(monkeypatch)
    adapter = ShellCheckAdapter()
    with (
        patch.object(adapter, "_find_runner", return_value=["/usr/bin/shellcheck"]),
        patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="[]")) as mock_run,
    ):
        adapter.audit_project(tmp_path)

    assert calls[0] == 1
    _assert_never_descended(visited, tmp_path)
    cmd = mock_run.call_args.args[0]
    assert "scripts/deploy.sh" in cmd
    assert not any("trap.sh" in arg for arg in cmd)


def test_phpstan_and_golang_adapters_prune_and_short_circuit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _populate_ignored_traps(tmp_path)

    php_adapter = PhpStanAdapter(allow_local_tools=True)
    go_adapter = GolangLintAdapter(allow_local_tools=True)

    # 1. Only ignored dirs have .php / .go -> both return False and never descend
    visited, _ = _record_os_walk(monkeypatch)
    with (
        patch.object(php_adapter, "_find_runner", return_value=["/usr/bin/phpstan"]),
        patch.object(go_adapter, "_find_runner", return_value=["/usr/bin/golangci-lint"]),
    ):
        assert php_adapter.is_available(tmp_path) is False
        assert go_adapter.is_available(tmp_path) is False
    _assert_never_descended(visited, tmp_path)

    # 2. Root-level .php and .go trigger immediate short-circuit without visiting child dirs
    (tmp_path / "index.php").write_text("<?php\n", encoding="utf-8")
    (tmp_path / "main.go").write_text("package main\n", encoding="utf-8")
    (tmp_path / "z_subdir").mkdir()
    (tmp_path / "z_subdir" / "other.txt").write_text("x", encoding="utf-8")

    visited_sc, _ = _record_os_walk(monkeypatch)
    with (
        patch.object(php_adapter, "_find_runner", return_value=["/usr/bin/phpstan"]),
        patch.object(go_adapter, "_find_runner", return_value=["/usr/bin/golangci-lint"]),
    ):
        assert php_adapter.is_available(tmp_path) is True
        assert go_adapter.is_available(tmp_path) is True

    # Because both matched at tmp_path root, os.walk never descended into z_subdir
    assert all("z_subdir" not in d for d in visited_sc)
