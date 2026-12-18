"""Tests for RuboCop adapter and Ruby Tree-sitter cognitive complexity."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.config import trust_repo_path, untrust_repo_path
from vibetrace.indexer.parsers import ParserFactory
from vibetrace.quality.adapters.rubocop import RuboCopAdapter
from vibetrace.quality.models import QualityCategory, QualitySeverity
from vibetrace.quality.service import QualityService
from vibetrace.quality.treesitter_complexity import analyze_treesitter_quality


def test_rubocop_adapter_parse_output(tmp_path: Path):
    sample_json = json.dumps(
        {
            "files": [
                {
                    "path": "app/user.rb",
                    "offenses": [
                        {
                            "severity": "convention",
                            "message": "Prefer single-quoted strings.",
                            "cop_name": "Style/StringLiterals",
                            "location": {"line": 12, "last_line": 12},
                        },
                        {
                            "severity": "warning",
                            "message": "Assignment branch condition size too high.",
                            "cop_name": "Metrics/AbcSize",
                            "location": {"line": 20, "last_line": 40},
                        },
                    ],
                }
            ]
        }
    )
    adapter = RuboCopAdapter()
    findings = adapter.parse_rubocop_output(sample_json, tmp_path)
    assert len(findings) == 2

    abc_finding = next(f for f in findings if f.rule_id == "ruby:S3776")
    assert abc_finding.category == QualityCategory.COMPLEXITY
    assert abc_finding.severity == QualitySeverity.HIGH
    assert abc_finding.rspec_id == "RSPEC-3776"


def test_ruby_treesitter_cognitive_complexity():
    ruby_code = """
class OrderProcessor
  def process_order(a, b, c, d, e, f, g, h)
    score = 0
    if a > 0
      for item in b
        if c && d
          score += 10
        end
      end
    end
    score
  end
end
"""
    parser = ParserFactory.get_parser("order.rb")
    assert parser is not None
    tree = parser.parse(ruby_code.encode("utf-8"))

    comps, findings = analyze_treesitter_quality(
        root_node=tree.root_node,
        file_path="app/order.rb",
        source_lines=ruby_code.splitlines(),
        complexity_threshold=5,
        language_prefix="ruby",
    )

    assert len(comps) == 1
    assert comps[0].name == "process_order"
    assert comps[0].cognitive_complexity > 5

    rule_ids = [f.rule_id for f in findings]
    assert "ruby:S107" in rule_ids, "Should detect 8 parameters"
    assert "ruby:S3776" in rule_ids, "Should detect cognitive complexity"


@patch("subprocess.run")
def test_rubocop_adapter_availability_check(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "repo"
    repo.mkdir()
    mock_run.return_value = MagicMock(returncode=0, stdout="1.60.0\n")

    # Untrusted repositories must skip RuboCop discovery entirely
    untrusted_adapter = RuboCopAdapter()
    with patch("shutil.which", return_value="/usr/bin/rubocop"):
        assert untrusted_adapter.is_available(repo) is False
    mock_run.assert_not_called()

    # Explicitly trusted repositories allow RuboCop discovery
    trusted_adapter = RuboCopAdapter(allow_local_tools=True)
    with patch("shutil.which", return_value="/usr/bin/rubocop"):
        assert trusted_adapter.is_available(repo) is True
    mock_run.assert_called_once()


@patch("subprocess.run")
def test_rubocop_adapter_blocks_bundler_when_untrusted_and_respects_trust_store(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "ruby_repo"
    repo.mkdir()
    (repo / "Gemfile").write_text('source "https://rubygems.org"\n', encoding="utf-8")
    app_rb = repo / "app.rb"
    app_rb.write_text("puts 'hi'\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="1.60.0\n")

    def fake_which(name: str, path: str | None = None) -> str | None:
        mapping = {
            "bundle": "/usr/bin/bundle",
            "bundle.bat": "/usr/bin/bundle.bat",
            "rubocop": "/usr/bin/rubocop",
            "rubocop.bat": "/usr/bin/rubocop.bat",
        }
        return mapping.get(name)

    adapter = RuboCopAdapter()
    with patch("vibetrace.quality.adapters.base.shutil.which", side_effect=fake_which):
        assert adapter.is_available(repo) is False
        assert adapter.audit_project(repo, [app_rb]) == []
        assert adapter.fix_files(repo, [app_rb]) == {"status": "unavailable", "fixed_files": 0}
        mock_run.assert_not_called()

        # Trusting the repository via ~/.vibetrace/trusted_repos.json enables Bundler runner
        trust_repo_path(repo)
        try:
            assert adapter.is_available(repo) is True
            assert mock_run.call_args.args[0][:3] == ["/usr/bin/bundle", "exec", "rubocop"]
        finally:
            assert untrust_repo_path(repo) is True

        # Revoking trust must immediately block execution on the same adapter instance
        mock_run.reset_mock()
        assert adapter.is_available(repo) is False
        mock_run.assert_not_called()


@patch("subprocess.run")
def test_rubocop_adapter_does_not_leak_cached_runner_across_project_roots(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    trusted_repo = tmp_path / "trusted_repo"
    trusted_repo.mkdir()
    untrusted_repo = tmp_path / "untrusted_repo"
    untrusted_repo.mkdir()
    untrusted_file = untrusted_repo / "app.rb"
    untrusted_file.write_text("x = 1\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout="1.60.0\n")
    trust_repo_path(trusted_repo)

    adapter = RuboCopAdapter()
    try:
        with patch(
            "vibetrace.quality.adapters.base.shutil.which",
            return_value="/usr/bin/rubocop",
        ):
            assert adapter.is_available(trusted_repo) is True
            mock_run.reset_mock()

            assert adapter.is_available(untrusted_repo) is False
            assert adapter.audit_project(untrusted_repo, [untrusted_file]) == []
            mock_run.assert_not_called()
    finally:
        untrust_repo_path(trusted_repo)


@patch("subprocess.run")
def test_rubocop_adapter_inserts_end_of_options_separator(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "ruby_opts"
    repo.mkdir()
    dash_file = repo / "--require=evil.rb"
    dash_file.write_text("puts 1\n", encoding="utf-8")
    normal_file = repo / "app.rb"
    normal_file.write_text("puts 2\n", encoding="utf-8")

    mock_run.side_effect = [
        MagicMock(returncode=0, stdout="1.60.0\n"),
        MagicMock(returncode=0, stdout='{"files": []}'),
        MagicMock(returncode=0, stdout='{"files": []}'),
    ]

    adapter = RuboCopAdapter(allow_local_tools=True)
    with patch(
        "vibetrace.quality.adapters.base.shutil.which",
        return_value="/usr/bin/rubocop",
    ):
        assert adapter.audit_project(repo, [dash_file, normal_file]) == []
        fix_res = adapter.fix_files(repo, [dash_file, normal_file])
        assert fix_res["status"] == "success"

    assert len(mock_run.call_args_list) == 3
    audit_cmd = mock_run.call_args_list[1].args[0]
    fix_cmd = mock_run.call_args_list[2].args[0]

    assert audit_cmd == [
        "/usr/bin/rubocop",
        "--format",
        "json",
        "--",
        "--require=evil.rb",
        "app.rb",
    ]
    assert fix_cmd == [
        "/usr/bin/rubocop",
        "-a",
        "--format",
        "json",
        "--",
        "--require=evil.rb",
        "app.rb",
    ]


@patch("subprocess.run")
def test_quality_service_forwards_allow_local_tools_to_rubocop(
    mock_run: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "ruby_service_repo"
    repo.mkdir()
    (repo / "Gemfile").write_text('source "https://rubygems.org"\n', encoding="utf-8")
    (repo / "app.rb").write_text("def greet\n  'hello'\nend\n", encoding="utf-8")

    mock_run.return_value = MagicMock(returncode=0, stdout='{"files": []}')

    def fake_which(name: str, path: str | None = None) -> str | None:
        if name in ("bundle", "bundle.bat"):
            return "/usr/bin/bundle"
        if name in ("rubocop", "rubocop.bat"):
            return "/usr/bin/rubocop"
        return None

    with patch("vibetrace.quality.adapters.base.shutil.which", side_effect=fake_which):
        # Untrusted audit & fix must not invoke Bundler or RuboCop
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
        assert "ruby" not in fix_untrusted["engines"]
        mock_run.assert_not_called()

        # Trusted audit & fix forward allow_local_tools=True to RuboCopAdapter
        QualityService.audit_project(
            db=None,
            project_root=repo,
            scan_all=True,
            allow_local_tools=True,
        )
        assert mock_run.called
        audit_cmds = [call.args[0] for call in mock_run.call_args_list]
        assert any(
            cmd[:3] == ["/usr/bin/bundle", "exec", "rubocop"] and "--" in cmd for cmd in audit_cmds
        )

        mock_run.reset_mock()
        fix_trusted = QualityService.fix_project(
            project_root=repo,
            allow_local_tools=True,
        )
        assert fix_trusted["engines"]["ruby"]["status"] == "success"
        fix_cmds = [call.args[0] for call in mock_run.call_args_list]
        assert any(
            cmd[:3] == ["/usr/bin/bundle", "exec", "rubocop"] and "-a" in cmd and "--" in cmd
            for cmd in fix_cmds
        )
