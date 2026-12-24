"""Unit tests for PHP PHPStan / Pint adapter and Sonar RSPEC translation."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.config import trust_repo_path, untrust_repo_path
from vibetrace.quality.adapters.php_stan import PhpStanAdapter
from vibetrace.quality.models import QualityCategory, QualitySeverity


def test_php_adapter_message_mapping(tmp_path: Path) -> None:
    """Verifies mapping of PHPStan JSON diagnostics to canonical Sonar RSPEC findings."""
    adapter = PhpStanAdapter()

    # 1. Cognitive complexity finding
    cog_msg = {
        "message": "Function process() has a cognitive complexity of 18 (max 15).",
        "line": 45,
        "identifier": "cognitiveComplexity.tooHigh",
    }
    f1 = adapter._map_message_to_finding(cog_msg, "src/Controller.php", tmp_path)
    assert f1 is not None
    assert f1.rspec_id == "RSPEC-3776"
    assert f1.category == QualityCategory.COMPLEXITY
    assert f1.severity == QualitySeverity.HIGH
    assert f1.file_path == "src/Controller.php"
    assert f1.start_line == 45

    # 2. Method not found / undefined symbol
    undef_msg = {
        "message": "Call to an undefined method App\\User::calculateTotal().",
        "line": 88,
        "identifier": "method.notFound",
    }
    f2 = adapter._map_message_to_finding(undef_msg, "src/Order.php", tmp_path)
    assert f2 is not None
    assert f2.rspec_id == "RSPEC-3785"
    assert f2.category == QualityCategory.RELIABILITY
    assert f2.severity == QualitySeverity.HIGH

    # 3. Deprecated method usage
    dep_msg = {
        "message": "Call to deprecated method legacyAuth() of class App\\Auth.",
        "line": 12,
        "identifier": "method.deprecated",
    }
    f3 = adapter._map_message_to_finding(dep_msg, "src/Login.php", tmp_path)
    assert f3 is not None
    assert f3.rspec_id == "RSPEC-1874"
    assert f3.category == QualityCategory.MAINTAINABILITY
    assert f3.severity == QualitySeverity.MEDIUM

    # 4. Unused variable
    unused_msg = {
        "message": "Variable $temp is unused.",
        "line": 20,
        "identifier": "variable.unused",
    }
    f4 = adapter._map_message_to_finding(unused_msg, "src/Helper.php", tmp_path)
    assert f4 is not None
    assert f4.rspec_id == "RSPEC-1481"
    assert f4.category == QualityCategory.MAINTAINABILITY
    assert f4.severity == QualitySeverity.LOW


def test_php_adapter_parse_phpstan_output(tmp_path: Path) -> None:
    """Verifies parsing of standard PHPStan JSON error format with multiple files."""
    adapter = PhpStanAdapter()

    sample_output = json.dumps(
        {
            "totals": {"errors": 0, "file_errors": 2},
            "files": {
                "src/Service.php": {
                    "errors": 1,
                    "messages": [
                        {
                            "message": "Method Service::run() has no return type specified.",
                            "line": 10,
                            "identifier": "return.missing",
                        }
                    ],
                },
                "src/Repository.php": {
                    "errors": 1,
                    "messages": [
                        {
                            "message": "Dead catch block, exception never thrown.",
                            "line": 50,
                            "identifier": "deadCode.unreachable",
                        }
                    ],
                },
            },
            "errors": [],
        }
    )

    findings = adapter._parse_phpstan_output(sample_output, tmp_path)
    assert len(findings) == 2
    rule_ids = {f.rspec_id for f in findings}
    assert "RSPEC-3626" in rule_ids
    assert "RSPEC-1854" in rule_ids


def test_php_adapter_audit_project_filtering(tmp_path: Path, monkeypatch) -> None:
    """Verifies audit_project filters findings to only target files in file_list."""
    adapter = PhpStanAdapter()

    sample_json = json.dumps(
        {
            "files": {
                "src/Target.php": {
                    "messages": [
                        {
                            "message": "Unused $var",
                            "line": 5,
                            "identifier": "variable.unused",
                        }
                    ]
                },
                "src/Ignored.php": {
                    "messages": [
                        {
                            "message": "Unused $other",
                            "line": 10,
                            "identifier": "variable.unused",
                        }
                    ]
                },
            }
        }
    )

    monkeypatch.setattr(adapter, "_run_phpstan", lambda root, args: sample_json)

    # Filter to only Target.php
    findings = adapter.audit_project(tmp_path, [tmp_path / "src" / "Target.php"])
    assert len(findings) == 1
    assert findings[0].file_path == "src/Target.php"


def test_php_adapter_availability_detection(tmp_path: Path) -> None:
    """Verifies is_available checks runner and composer.json or .php files."""
    adapter = PhpStanAdapter()
    assert adapter.is_available(tmp_path) is False

    comp = tmp_path / "composer.json"
    comp.write_text('{"name": "vendor/project"}\n', encoding="utf-8")

    if adapter._find_runner(tmp_path):
        assert adapter.is_available(tmp_path) is True


@patch("subprocess.run")
def test_php_adapter_blocks_untrusted_repo_and_respects_trust_store(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies PhpStanAdapter requires repo trust even when system binaries exist on PATH."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "php_repo"
    repo.mkdir()
    (repo / "composer.json").write_text('{"name": "vendor/project"}\n', encoding="utf-8")
    (repo / "phpstan.neon").write_text("parameters:\n  level: 5\n", encoding="utf-8")
    app_php = repo / "app.php"
    app_php.write_text("<?php\necho 'hi';\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout='{"files": {}}')

    def fake_which(name: str, path: str | None = None) -> str | None:
        mapping = {
            "phpstan": "/usr/bin/phpstan",
            "pint": "/usr/bin/pint",
            "php-cs-fixer": "/usr/bin/php-cs-fixer",
        }
        return mapping.get(name)

    adapter = PhpStanAdapter()
    with patch("vibetrace.quality.adapters.base.shutil.which", side_effect=fake_which):
        assert adapter._find_runner(repo) is None
        assert adapter._find_fixer(repo) is None
        assert adapter.is_available(repo) is False
        assert adapter._run_phpstan(repo, ["."]) == ""
        assert adapter.audit_project(repo, [app_php]) == []
        fix_res = adapter.fix_files(repo, [app_php])
        assert fix_res["available"] is False
        assert fix_res["success"] is False
        mock_run.assert_not_called()

        # Explicit allow_local_tools=True enables runner and fixer
        explicit = PhpStanAdapter(allow_local_tools=True)
        assert explicit.is_available(repo) is True
        assert explicit._find_fixer(repo) == ["/usr/bin/pint"]
        assert explicit.audit_project(repo, [app_php]) == []
        assert explicit.fix_files(repo, [app_php])["available"] is True
        assert mock_run.called

        # User trust store enables default adapter
        mock_run.reset_mock()
        trust_repo_path(repo)
        try:
            assert adapter.is_available(repo) is True
            assert adapter._find_fixer(repo) == ["/usr/bin/pint"]
            assert mock_run.called
        finally:
            assert untrust_repo_path(repo) is True

        # Revoking trust immediately blocks execution on the same adapter instance
        mock_run.reset_mock()
        assert adapter._find_runner(repo) is None
        assert adapter._find_fixer(repo) is None
        assert adapter.is_available(repo) is False
        assert adapter._run_phpstan(repo, ["."]) == ""
        assert adapter.fix_files(repo, [app_php])["available"] is False
        mock_run.assert_not_called()


@patch("subprocess.run")
def test_php_adapter_does_not_leak_cached_runner_or_fixer_across_project_roots(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    trusted_repo = tmp_path / "trusted_php"
    trusted_repo.mkdir()
    (trusted_repo / "composer.json").write_text("{}\n", encoding="utf-8")

    untrusted_repo = tmp_path / "untrusted_php"
    untrusted_repo.mkdir()
    (untrusted_repo / "composer.json").write_text("{}\n", encoding="utf-8")
    untrusted_file = untrusted_repo / "app.php"
    untrusted_file.write_text("<?php\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="PHPStan 1.11.0\n")
    trust_repo_path(trusted_repo)

    def fake_which(name: str, path: str | None = None) -> str | None:
        if name == "phpstan":
            return "/usr/bin/phpstan"
        if name == "pint":
            return "/usr/bin/pint"
        return None

    adapter = PhpStanAdapter()
    try:
        with patch("vibetrace.quality.adapters.base.shutil.which", side_effect=fake_which):
            assert adapter.is_available(trusted_repo) is True
            assert adapter._find_fixer(trusted_repo) == ["/usr/bin/pint"]
            mock_run.reset_mock()

            assert adapter.is_available(untrusted_repo) is False
            assert adapter._find_fixer(untrusted_repo) is None
            assert adapter.audit_project(untrusted_repo, [untrusted_file]) == []
            assert adapter.fix_files(untrusted_repo, [untrusted_file])["available"] is False
            mock_run.assert_not_called()
    finally:
        untrust_repo_path(trusted_repo)
