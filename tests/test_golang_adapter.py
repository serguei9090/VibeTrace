"""Unit tests for Go golangci-lint adapter and Sonar RSPEC translation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.config import trust_repo_path, untrust_repo_path
from vibetrace.quality.adapters.golang_lint import GolangLintAdapter
from vibetrace.quality.models import QualityCategory, QualitySeverity
from vibetrace.quality.service import QualityService


def test_golang_adapter_issue_mapping(tmp_path: Path) -> None:
    """Verifies mapping of golangci-lint JSON issues to Sonar RSPEC findings."""
    adapter = GolangLintAdapter()

    # 1. gocyclo complexity issue
    gocyclo_issue = {
        "FromLinter": "gocyclo",
        "Text": "cyclomatic complexity 18 of func `Compute` is high (> 15)",
        "Severity": "warning",
        "Pos": {
            "Filename": "pkg/calc/compute.go",
            "Line": 45,
            "Column": 1,
        },
    }

    f1 = adapter._map_issue_to_finding(gocyclo_issue, tmp_path)
    assert f1 is not None
    assert f1.rspec_id == "RSPEC-3776"
    assert f1.category == QualityCategory.COMPLEXITY
    assert f1.severity == QualitySeverity.HIGH
    assert f1.file_path == "pkg/calc/compute.go"
    assert f1.start_line == 45

    # 2. errcheck unhandled error issue
    errcheck_issue = {
        "FromLinter": "errcheck",
        "Text": "Error return value of `os.Remove` is not checked",
        "Severity": "error",
        "Pos": {
            "Filename": "main.go",
            "Line": 12,
            "Column": 5,
        },
    }

    f2 = adapter._map_issue_to_finding(errcheck_issue, tmp_path)
    assert f2 is not None
    assert f2.rspec_id == "RSPEC-2970"
    assert f2.category == QualityCategory.RELIABILITY
    assert f2.severity == QualitySeverity.HIGH


def test_golang_adapter_audit_project_filtering(tmp_path: Path, monkeypatch) -> None:
    """Verifies audit_project filters issues by target file list."""
    adapter = GolangLintAdapter()

    issues = [
        {
            "FromLinter": "ineffassign",
            "Text": "ineffectual assignment to err",
            "Pos": {"Filename": "handler.go", "Line": 25},
        },
        {
            "FromLinter": "unused",
            "Text": "func `helper` is unused",
            "Pos": {"Filename": "unused.go", "Line": 80},
        },
    ]

    monkeypatch.setattr(adapter, "_run_golangci_lint", lambda root, args: issues)

    # Filter to only handler.go
    findings = adapter.audit_project(tmp_path, [tmp_path / "handler.go"])
    assert len(findings) == 1
    assert findings[0].file_path == "handler.go"
    assert findings[0].rspec_id == "RSPEC-1854"


def test_golang_adapter_availability_detection(tmp_path: Path) -> None:
    """Verifies is_available checks runner and go.mod presence."""
    adapter = GolangLintAdapter()
    assert adapter.is_available(tmp_path) is False

    go_mod = tmp_path / "go.mod"
    go_mod.write_text("module example.com/test\n\ngo 1.22\n", encoding="utf-8")

    if adapter._find_runner(tmp_path):
        assert adapter.is_available(tmp_path) is True


def test_golang_adapter_output_shapes_and_fix_scope(tmp_path: Path, monkeypatch) -> None:
    """Verifies parsing of JSON array/dict shapes, exit code handling, and fix scope arguments."""
    import subprocess

    adapter = GolangLintAdapter(allow_local_tools=True)
    array_json = (
        '[{"FromLinter": "errcheck", "Text": "Error return value not checked", '
        '"Pos": {"Filename": "main.go", "Line": 10}}]'
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args=args[0], returncode=0, stdout=array_json, stderr=""
        ),
    )
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["golangci-lint"])

    findings = adapter.audit_project(tmp_path)
    assert len(findings) == 1
    assert findings[0].rule_id == "go:S2970"
    assert findings[0].rspec_id == "RSPEC-2970"

    # 2. Process exit with error code (e.g. 2 for syntax error)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args=args[0], returncode=2, stdout="", stderr="compilation failure"
        ),
    )
    assert adapter._run_golangci_lint(tmp_path, ["./..."]) == []

    # 3. fix_files targets specific files
    executed_cmds = []

    def mock_fix_run(cmd, **kwargs):
        executed_cmds.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", mock_fix_run)
    file_to_fix = tmp_path / "pkg" / "service.go"
    adapter.fix_files(tmp_path, [file_to_fix])

    assert len(executed_cmds) == 1
    assert "pkg/service.go" in executed_cmds[0]
    assert "./..." not in executed_cmds[0]


@patch("subprocess.run")
def test_golang_adapter_blocks_untrusted_repo_and_respects_trust_store(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies GolangLintAdapter requires repo trust even when binaries exist on system PATH."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "go_repo"
    repo.mkdir()
    (repo / "go.mod").write_text("module example.com/test\n\ngo 1.22\n", encoding="utf-8")
    (repo / ".golangci.yml").write_text("linters:\n  enable:\n    - gocyclo\n", encoding="utf-8")
    main_go = repo / "main.go"
    main_go.write_text("package main\nfunc main() {}\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="[]")

    def fake_which(name: str, path: str | None = None) -> str | None:
        if name == "golangci-lint":
            return "/usr/bin/golangci-lint"
        if name == "go":
            return "/usr/bin/go"
        return None

    adapter = GolangLintAdapter()
    with patch("vibetrace.quality.adapters.base.shutil.which", side_effect=fake_which):
        assert adapter._find_runner(repo) is None
        assert adapter.is_available(repo) is False
        assert adapter._run_golangci_lint(repo, ["./..."]) == []
        assert adapter.audit_project(repo, [main_go]) == []
        fix_res = adapter.fix_files(repo, [main_go])
        assert fix_res["available"] is False
        assert fix_res["success"] is False
        mock_run.assert_not_called()

        # Explicit allow_local_tools=True allows discovery and execution
        explicit = GolangLintAdapter(allow_local_tools=True)
        assert explicit.is_available(repo) is True
        assert explicit.audit_project(repo, [main_go]) == []
        assert explicit.fix_files(repo, [main_go])["available"] is True
        assert mock_run.called

        # Trusting via ~/.vibetrace/trusted_repos.json enables default adapter
        mock_run.reset_mock()
        trust_repo_path(repo)
        try:
            assert adapter.is_available(repo) is True
            assert mock_run.call_args.args[0][0] == "/usr/bin/golangci-lint"
        finally:
            assert untrust_repo_path(repo) is True

        # Revoking trust immediately blocks execution on the same adapter instance
        mock_run.reset_mock()
        assert adapter._find_runner(repo) is None
        assert adapter.is_available(repo) is False
        assert adapter._run_golangci_lint(repo, ["./..."]) == []
        assert adapter.fix_files(repo, [main_go])["available"] is False
        mock_run.assert_not_called()


@patch("subprocess.run")
def test_golang_adapter_does_not_leak_cached_runner_across_project_roots(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    trusted_repo = tmp_path / "trusted_go"
    trusted_repo.mkdir()
    (trusted_repo / "go.mod").write_text("module example.com/a\n", encoding="utf-8")

    untrusted_repo = tmp_path / "untrusted_go"
    untrusted_repo.mkdir()
    (untrusted_repo / "go.mod").write_text("module example.com/b\n", encoding="utf-8")
    untrusted_file = untrusted_repo / "main.go"
    untrusted_file.write_text("package main\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="golangci-lint 1.61.0\n")
    trust_repo_path(trusted_repo)

    adapter = GolangLintAdapter()
    try:
        with patch(
            "vibetrace.quality.adapters.base.shutil.which",
            return_value="/usr/bin/golangci-lint",
        ):
            assert adapter.is_available(trusted_repo) is True
            mock_run.reset_mock()

            assert adapter.is_available(untrusted_repo) is False
            assert adapter.audit_project(untrusted_repo, [untrusted_file]) == []
            mock_run.assert_not_called()
    finally:
        untrust_repo_path(trusted_repo)


@patch("subprocess.run")
def test_quality_service_forwards_allow_local_tools_to_golang(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "go_service_repo"
    repo.mkdir()
    (repo / "go.mod").write_text("module example.com/svc\n\ngo 1.22\n", encoding="utf-8")
    (repo / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="[]")

    with patch(
        "vibetrace.quality.adapters.base.shutil.which",
        return_value="/usr/bin/golangci-lint",
    ):
        QualityService.audit_project(
            db=None,
            project_root=repo,
            scan_all=True,
            allow_local_tools=False,
        )
        fix_untrusted = QualityService.fix_project(
            project_root=repo,
            allow_local_tools=False,
        )
        assert "golang" not in fix_untrusted["engines"]
        mock_run.assert_not_called()

        QualityService.audit_project(
            db=None,
            project_root=repo,
            scan_all=True,
            allow_local_tools=True,
        )
        assert mock_run.called

        mock_run.reset_mock()
        fix_trusted = QualityService.fix_project(
            project_root=repo,
            allow_local_tools=True,
        )
        assert fix_trusted["engines"]["golang"]["available"] is True
        assert mock_run.called
