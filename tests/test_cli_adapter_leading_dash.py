"""Unit and integration tests for neutralizing leading-dash filenames across CLI adapters."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from vibetrace.quality.adapters.base import (
    normalize_finding_path,
    sanitize_cli_path_arg,
    sanitize_cli_path_args,
)
from vibetrace.quality.adapters.biome import BiomeAdapter
from vibetrace.quality.adapters.golang_lint import GolangLintAdapter
from vibetrace.quality.adapters.php_stan import PhpStanAdapter
from vibetrace.quality.adapters.python_pyright import PyrightAdapter
from vibetrace.quality.adapters.python_ruff import RuffAdapter
from vibetrace.quality.adapters.shellcheck import ShellCheckAdapter
from vibetrace.quality.adapters.sql_fluff import SqlFluffAdapter
from vibetrace.quality.service import QualityService
from vibetrace.security.adapters.semgrep import SemgrepAdapter


def test_shared_path_helpers(tmp_path: Path) -> None:
    """Verifies sanitize_cli_path_arg, sanitize_cli_path_args, and normalize_finding_path."""
    assert sanitize_cli_path_arg("--output-file=canary.py") == "./--output-file=canary.py"
    assert sanitize_cli_path_arg(Path("-evil.sh")) == "./-evil.sh"
    assert sanitize_cli_path_arg("./--already-safe.py") == "./--already-safe.py"
    assert sanitize_cli_path_arg("src/app.py") == "src/app.py"
    assert sanitize_cli_path_arg(".") == "."

    assert sanitize_cli_path_args(["--foo.py", "bar.py"], with_separator=True) == [
        "--",
        "./--foo.py",
        "bar.py",
    ]
    assert sanitize_cli_path_args(["--foo.py", "bar.py"], with_separator=False) == [
        "./--foo.py",
        "bar.py",
    ]
    assert sanitize_cli_path_args([], with_separator=True) == []

    assert (
        normalize_finding_path("./--output-file=canary.py", tmp_path) == "--output-file=canary.py"
    )
    assert normalize_finding_path("././sub/app.py", tmp_path) == "sub/app.py"
    assert normalize_finding_path(tmp_path / "src" / "app.py", tmp_path) == "src/app.py"
    assert normalize_finding_path("./--version.sh", None) == "--version.sh"


def test_shellcheck_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """ShellCheckAdapter passes -- and ./ prefix for leading-dash scripts and normalizes output."""
    adapter = ShellCheckAdapter()
    monkeypatch.setattr(adapter, "_find_runner", lambda root=None: ["shellcheck"])

    script = tmp_path / "--version.sh"
    script.write_text("#!/bin/sh\necho $1\n", encoding="utf-8")

    captured_cmds: list[list[str]] = []
    fake_output = json.dumps(
        [
            {
                "file": "./--version.sh",
                "line": 2,
                "endLine": 2,
                "level": "warning",
                "code": 2086,
                "message": "Double quote to prevent globbing and word splitting.",
            }
        ]
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # 1. Explicit file_list
    findings = adapter.audit_project(tmp_path, [script])
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--version.sh"]
    assert len(findings) == 1
    assert findings[0].file_path == "--version.sh"

    # 2. Full project rglob
    captured_cmds.clear()
    findings_all = adapter.audit_project(tmp_path, None)
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert "./--version.sh" in captured_cmds[0][sep_idx + 1 :]
    assert len(findings_all) == 1
    assert findings_all[0].file_path == "--version.sh"


def test_golang_lint_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """GolangLintAdapter passes -- and ./ prefix in audit and fix, preserving target filtering."""
    adapter = GolangLintAdapter(allow_local_tools=True)
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["golangci-lint"])

    go_file = tmp_path / "--config=evil.go"
    go_file.write_text("package main\n", encoding="utf-8")

    captured_cmds: list[list[str]] = []
    fake_output = json.dumps(
        {
            "Issues": [
                {
                    "FromLinter": "errcheck",
                    "Text": "Error return value not checked",
                    "Pos": {"Filename": "./--config=evil.go", "Line": 5},
                }
            ]
        }
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # Audit
    findings = adapter.audit_project(tmp_path, [go_file])
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--config=evil.go"]
    assert len(findings) == 1
    assert findings[0].file_path == "--config=evil.go"

    # Fix
    captured_cmds.clear()
    adapter.fix_files(tmp_path, [go_file])
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--config=evil.go"]


def test_phpstan_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """PhpStanAdapter passes -- and ./ prefix in audit and fix, preserving target filtering."""
    adapter = PhpStanAdapter(allow_local_tools=True)
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["phpstan"])
    monkeypatch.setattr(adapter, "_find_fixer", lambda root: ["pint"])

    php_file = tmp_path / "--level=max.php"
    php_file.write_text("<?php\n$x = 1;\n", encoding="utf-8")

    captured_cmds: list[list[str]] = []
    fake_output = json.dumps(
        {
            "files": {
                "./--level=max.php": {
                    "messages": [
                        {
                            "message": "Variable $x is unused.",
                            "line": 2,
                            "identifier": "variable.unused",
                        }
                    ]
                }
            }
        }
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # Audit
    findings = adapter.audit_project(tmp_path, [php_file])
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--level=max.php"]
    assert len(findings) == 1
    assert findings[0].file_path == "--level=max.php"

    # Fix
    captured_cmds.clear()
    res = adapter.fix_files(tmp_path, [php_file])
    assert res["files_count"] == 1
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--level=max.php"]


def test_sqlfluff_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """SqlFluffAdapter passes -- and ./ prefix in audit and fix, normalizing finding paths."""
    adapter = SqlFluffAdapter(allow_local_tools=True)
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["sqlfluff"])

    sql_file = tmp_path / "--dialect=postgres.sql"
    sql_file.write_text("select 1;\n", encoding="utf-8")

    captured_cmds: list[list[str]] = []
    fake_output = json.dumps(
        [
            {
                "filepath": "./--dialect=postgres.sql",
                "violations": [
                    {
                        "line_no": 1,
                        "code": "CP01",
                        "description": "Keywords must be upper case.",
                    }
                ],
            }
        ]
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # Audit
    findings = adapter.audit_project(tmp_path, [sql_file])
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--dialect=postgres.sql"]
    assert len(findings) == 1
    assert findings[0].file_path == "--dialect=postgres.sql"

    # Fix
    captured_cmds.clear()
    adapter.fix_files(tmp_path, [sql_file])
    assert len(captured_cmds) == 1
    assert "--" in captured_cmds[0]
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--dialect=postgres.sql"]


def test_biome_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """BiomeAdapter places flags before -- and prefixes leading-dash paths with ./."""
    adapter = BiomeAdapter()
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["biome"])

    ts_file = tmp_path / "--config-path=evil.ts"
    ts_file.write_text("eval('x');\n", encoding="utf-8")

    captured_cmds: list[list[str]] = []
    fake_sarif = json.dumps(
        {
            "runs": [
                {
                    "results": [
                        {
                            "ruleId": "lint/security/noGlobalEval",
                            "message": {"text": "eval() exposes to security risks."},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "./--config-path=evil.ts"},
                                        "region": {"startLine": 1, "endLine": 1},
                                    }
                                }
                            ],
                        }
                    ]
                }
            ]
        }
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_sarif, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # audit_file
    findings_single = adapter.audit_file(ts_file, tmp_path)
    assert len(captured_cmds) == 1
    sep_idx = captured_cmds[0].index("--")
    assert "--vcs-use-ignore-file=false" in captured_cmds[0][:sep_idx]
    assert captured_cmds[0][sep_idx + 1 :] == ["./--config-path=evil.ts"]
    assert len(findings_single) == 1
    assert findings_single[0].file_path == "--config-path=evil.ts"

    # audit_project
    captured_cmds.clear()
    findings_batch = adapter.audit_project(tmp_path, [ts_file])
    assert len(captured_cmds) == 1
    sep_idx = captured_cmds[0].index("--")
    assert "--vcs-use-ignore-file=false" in captured_cmds[0][:sep_idx]
    assert captured_cmds[0][sep_idx + 1 :] == ["./--config-path=evil.ts"]
    assert len(findings_batch) == 1
    assert findings_batch[0].file_path == "--config-path=evil.ts"

    # fix_files
    captured_cmds.clear()
    adapter.fix_files(tmp_path, [ts_file])
    assert len(captured_cmds) == 1
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--config-path=evil.ts"]


def test_ruff_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """RuffAdapter passes -- and ./ prefix in audit_file, audit_project, and fix_files."""
    adapter = RuffAdapter()
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["ruff"])

    evil_rel = Path("--output-file=canary.py")
    captured_cmds: list[list[str]] = []
    fake_output = json.dumps(
        [
            {
                "code": "F401",
                "filename": "./--output-file=canary.py",
                "location": {"row": 1, "column": 1},
                "end_location": {"row": 1, "column": 10},
                "message": "`os` imported but unused",
            }
        ]
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # audit_file
    findings = adapter.audit_file(evil_rel, tmp_path)
    assert len(captured_cmds) == 1
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--output-file=canary.py"]
    assert len(findings) == 1
    assert findings[0].file_path == "--output-file=canary.py"

    # audit_project
    captured_cmds.clear()
    findings_proj = adapter.audit_project(tmp_path, [evil_rel])
    assert len(captured_cmds) == 1
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--output-file=canary.py"]
    assert len(findings_proj) == 1
    assert findings_proj[0].file_path == "--output-file=canary.py"

    # fix_files (both check --fix and format)
    captured_cmds.clear()
    res = adapter.fix_files(tmp_path, [evil_rel])
    assert res["files_count"] == 1
    assert len(captured_cmds) == 2
    for cmd in captured_cmds:
        sep_idx = cmd.index("--")
        assert cmd[sep_idx + 1 :] == ["./--output-file=canary.py"]


def test_pyright_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """PyrightAdapter uses ./ prefixing (without --, which pyright treats as a file)."""
    adapter = PyrightAdapter()
    monkeypatch.setattr(adapter, "_find_runner", lambda root: ["pyright"])

    evil_rel = Path("--output-file=canary.py")
    captured_cmds: list[list[str]] = []
    fake_output = json.dumps(
        {
            "generalDiagnostics": [
                {
                    "file": "./--output-file=canary.py",
                    "severity": "error",
                    "message": "Type mismatch",
                    "range": {"start": {"line": 0}, "end": {"line": 0}},
                    "rule": "reportGeneralTypeIssues",
                }
            ]
        }
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # audit_file
    findings = adapter.audit_file(evil_rel, tmp_path)
    assert len(captured_cmds) == 1
    assert "--" not in captured_cmds[0]
    assert captured_cmds[0][-1] == "./--output-file=canary.py"
    assert len(findings) == 1
    assert findings[0].file_path == "--output-file=canary.py"

    # audit_project
    captured_cmds.clear()
    findings_proj = adapter.audit_project(tmp_path, [evil_rel])
    assert len(captured_cmds) == 1
    assert "--" not in captured_cmds[0]
    assert captured_cmds[0][-1] == "./--output-file=canary.py"
    assert len(findings_proj) == 1
    assert findings_proj[0].file_path == "--output-file=canary.py"


def test_semgrep_neutralizes_leading_dash_filenames(tmp_path: Path, monkeypatch) -> None:
    """SemgrepAdapter passes -- and ./ prefix for leading-dash target_files."""
    captured_cmds: list[list[str]] = []
    fake_sarif = json.dumps(
        {
            "runs": [
                {
                    "tool": {"driver": {"name": "semgrep", "rules": []}},
                    "results": [
                        {
                            "ruleId": "python.lang.security.audit.eval-detected",
                            "level": "error",
                            "message": {"text": "Detected eval()"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "./--output-file=canary.py"},
                                        "region": {"startLine": 1, "endLine": 1},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    )

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=fake_sarif, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with patch.object(SemgrepAdapter, "is_available", return_value=True):
        findings = SemgrepAdapter.scan_project(
            tmp_path,
            target_files=["--output-file=canary.py", "app.py"],
        )

    assert len(captured_cmds) == 1
    sep_idx = captured_cmds[0].index("--")
    assert captured_cmds[0][sep_idx + 1 :] == ["./--output-file=canary.py", "app.py"]
    assert len(findings) == 1
    assert findings[0].file_path == "--output-file=canary.py"


def test_quality_service_end_to_end_leading_dash_proof(tmp_path: Path) -> None:
    """End-to-end verification matching the local proof against Ruff and QualityService."""
    adapter = RuffAdapter()
    if not adapter.is_available(tmp_path):
        pytest.skip("ruff not available in environment")

    (tmp_path / "app.py").write_text("import os\nx = 1\n", encoding="utf-8")
    (tmp_path / "--output-file=canary_written.py").write_text("", encoding="utf-8")

    orig_cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        report = QualityService.audit_project(
            db=None,
            project_root=Path("."),
            scan_all=True,
            allow_local_tools=False,
        )
    finally:
        os.chdir(orig_cwd)

    assert not (tmp_path / "canary_written.py").exists()
    assert any(f.file_path == "app.py" and f.rule_id.startswith("python:") for f in report.findings)
