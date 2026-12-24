"""Tests for SQLFluff adapter."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.config import trust_repo_path, untrust_repo_path
from vibetrace.quality.adapters.sql_fluff import SqlFluffAdapter
from vibetrace.quality.models import QualityCategory, QualitySeverity


def test_sqlfluff_adapter_parse_output(tmp_path: Path):
    sample_json = json.dumps(
        [
            {
                "filepath": "queries/users.sql",
                "violations": [
                    {
                        "line_no": 1,
                        "line_pos": 1,
                        "code": "CP01",
                        "description": "Keywords must be consistently upper case.",
                        "name": "capitalisation.keywords",
                    },
                    {
                        "line_no": 5,
                        "line_pos": 1,
                        "code": "ST06",
                        "description": "Select wildcards then other columns.",
                        "name": "structure.column_order",
                    },
                    {
                        "line_no": 10,
                        "line_pos": 1,
                        "code": "AM04",
                        "description": "Query produces an un-named column.",
                        "name": "ambiguous.column_naming",
                    },
                ],
            }
        ]
    )
    adapter = SqlFluffAdapter()
    findings = adapter.parse_sqlfluff_output(sample_json, tmp_path)
    assert len(findings) == 3

    st06 = next(f for f in findings if f.rule_id == "sql:S106")
    assert st06.severity == QualitySeverity.MEDIUM
    assert st06.category == QualityCategory.MAINTAINABILITY
    assert st06.rspec_id == "RSPEC-106"

    cp01 = next(f for f in findings if f.rule_id == "sql:S104")
    assert cp01.severity == QualitySeverity.LOW
    assert cp01.category == QualityCategory.CODE_SMELL

    am04 = next(f for f in findings if f.rule_id == "sql:S3776")
    assert am04.category == QualityCategory.COMPLEXITY


@patch("subprocess.run")
def test_sqlfluff_adapter_availability(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "sql_repo"
    repo.mkdir()
    mock_run.return_value = MagicMock(returncode=0, stdout="sqlfluff, version 3.0.0\n")

    # Untrusted repositories must skip SQLFluff discovery entirely
    untrusted_adapter = SqlFluffAdapter()
    with patch("shutil.which", return_value="/usr/bin/sqlfluff"):
        assert untrusted_adapter.is_available(repo) is False
    mock_run.assert_not_called()

    # Explicitly trusted repositories allow SQLFluff discovery
    trusted_adapter = SqlFluffAdapter(allow_local_tools=True)
    with patch("shutil.which", return_value="/usr/bin/sqlfluff"):
        assert trusted_adapter.is_available(repo) is True
    mock_run.assert_called_once()


@patch("subprocess.run")
def test_sqlfluff_adapter_blocks_untrusted_repo_and_respects_trust_store(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies SqlFluffAdapter requires repo trust even when sqlfluff exists on system PATH."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "sql_trust_repo"
    repo.mkdir()
    (repo / ".sqlfluff").write_text("[sqlfluff]\ndialect = ansi\n", encoding="utf-8")
    query_sql = repo / "query.sql"
    query_sql.write_text("select 1;\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="[]")

    adapter = SqlFluffAdapter()
    with patch("vibetrace.quality.adapters.base.shutil.which", return_value="/usr/bin/sqlfluff"):
        assert adapter._find_runner(repo) is None
        assert adapter.is_available(repo) is False
        assert adapter.audit_project(repo, [query_sql]) == []
        assert adapter.fix_files(repo, [query_sql]) == {"status": "unavailable", "fixed_files": 0}
        mock_run.assert_not_called()

        # Trusting via ~/.vibetrace/trusted_repos.json enables default adapter
        trust_repo_path(repo)
        try:
            assert adapter.is_available(repo) is True
            assert adapter.audit_project(repo, [query_sql]) == []
            assert adapter.fix_files(repo, [query_sql])["status"] == "success"
            assert mock_run.called
        finally:
            assert untrust_repo_path(repo) is True

        # Revoking trust immediately blocks execution on the same adapter instance
        mock_run.reset_mock()
        assert adapter._find_runner(repo) is None
        assert adapter.is_available(repo) is False
        assert adapter.audit_project(repo, [query_sql]) == []
        assert adapter.fix_files(repo, [query_sql]) == {"status": "unavailable", "fixed_files": 0}
        mock_run.assert_not_called()


@patch("subprocess.run")
def test_sqlfluff_adapter_does_not_leak_cached_runner_across_project_roots(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    trusted_repo = tmp_path / "trusted_sql"
    trusted_repo.mkdir()
    untrusted_repo = tmp_path / "untrusted_sql"
    untrusted_repo.mkdir()
    untrusted_file = untrusted_repo / "query.sql"
    untrusted_file.write_text("select 1;\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="sqlfluff, version 3.0.0\n")
    trust_repo_path(trusted_repo)

    adapter = SqlFluffAdapter()
    try:
        with patch(
            "vibetrace.quality.adapters.base.shutil.which",
            return_value="/usr/bin/sqlfluff",
        ):
            assert adapter.is_available(trusted_repo) is True
            mock_run.reset_mock()

            assert adapter.is_available(untrusted_repo) is False
            assert adapter.audit_project(untrusted_repo, [untrusted_file]) == []
            assert adapter.fix_files(untrusted_repo, [untrusted_file]) == {
                "status": "unavailable",
                "fixed_files": 0,
            }
            mock_run.assert_not_called()
    finally:
        untrust_repo_path(trusted_repo)
