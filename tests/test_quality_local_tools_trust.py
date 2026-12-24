"""Security and regression tests requiring explicit trust for repository-local linters."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from vibetrace.config import trust_repo_path, untrust_repo_path
from vibetrace.quality.adapters.base import (
    is_local_tools_allowed,
    is_path_inside_project,
    resolve_binary,
)
from vibetrace.quality.adapters.biome import BiomeAdapter
from vibetrace.quality.adapters.php_stan import PhpStanAdapter
from vibetrace.quality.adapters.python_pyright import PyrightAdapter
from vibetrace.quality.adapters.python_ruff import RuffAdapter
from vibetrace.quality.adapters.rubocop import RuboCopAdapter
from vibetrace.quality.adapters.sql_fluff import SqlFluffAdapter
from vibetrace.quality.adapters.typescript_tsc import TypeScriptAdapter
from vibetrace.quality.service import QualityService


def _write_canary_executable(path: Path, marker: Path, stdout_line: str = "1.0.0") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'#!/bin/sh\nprintf "executed\\n" > "{marker}"\necho "{stdout_line}"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_resolve_binary_rejects_project_local_paths_symlinks_and_path_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    user_bin = fake_home / ".vibetrace" / "bin"
    user_bin.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "untrusted_repo"
    local_bin_dir = repo / "node_modules" / ".bin"
    local_bin_dir.mkdir(parents=True)
    local_bin = local_bin_dir / "biome"
    local_bin.write_text("#!/bin/sh\necho local\n", encoding="utf-8")
    local_bin.chmod(0o755)

    safe_bin_dir = tmp_path / "system_bin"
    safe_bin_dir.mkdir(parents=True)
    safe_bin = safe_bin_dir / "biome"
    safe_bin.write_text("#!/bin/sh\necho safe\n", encoding="utf-8")
    safe_bin.chmod(0o755)

    # 1. Direct path inside project_root is rejected by default
    assert is_path_inside_project(local_bin, repo) is True
    assert resolve_binary(local_bin, repo) is None
    assert resolve_binary(str(local_bin), repo) is None
    assert resolve_binary(local_bin, repo, allow_local_tools=True) == str(local_bin)

    # 2. Symlink in ~/.vibetrace/bin pointing into project_root is rejected when untrusted
    symlink_bin = user_bin / "biome"
    try:
        symlink_bin.symlink_to(local_bin)
    except OSError:
        symlink_bin = None

    if symlink_bin is not None:
        assert is_path_inside_project(symlink_bin, repo) is True
        assert resolve_binary(symlink_bin, repo) is None
        assert resolve_binary(symlink_bin, repo, allow_local_tools=True) == str(symlink_bin)

    # 3. PATH with project-local dir prepended falls back to safe system bin
    monkeypatch.setenv("PATH", f"{local_bin_dir}{os.pathsep}{safe_bin_dir}")
    assert resolve_binary("biome", repo) == str(safe_bin)

    # 4. PATH containing only project-local dir returns None when untrusted
    monkeypatch.setenv("PATH", str(local_bin_dir))
    assert resolve_binary("biome", repo) is None
    assert resolve_binary("biome", repo, allow_local_tools=True) == str(local_bin)

    # 5. Repository-controlled .vibetrace.toml never grants trust
    (repo / ".vibetrace.toml").write_text(
        "[quality]\nallow_local_tools = true\n",
        encoding="utf-8",
    )
    assert is_local_tools_allowed(repo) is False
    assert resolve_binary(local_bin, repo) is None

    # 6. User-owned ~/.vibetrace/trusted_repos.json explicitly opts the repo in
    trust_repo_path(repo)
    try:
        assert is_local_tools_allowed(repo) is True
        assert resolve_binary(local_bin, repo) == str(local_bin)
    finally:
        assert untrust_repo_path(repo) is True
    assert is_local_tools_allowed(repo) is False


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable canary scripts")
def test_all_six_adapters_and_php_fixer_block_local_binaries_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "untrusted_polyglot"
    repo.mkdir()
    (repo / "tsconfig.json").write_text('{"compilerOptions": {}}\n', encoding="utf-8")
    (repo / "composer.json").write_text("{}\n", encoding="utf-8")

    markers: dict[str, Path] = {}
    local_bins = {
        "biome": repo / "node_modules" / ".bin" / "biome",
        "tsc": repo / "node_modules" / ".bin" / "tsc",
        "ruff": repo / ".venv" / "bin" / "ruff",
        "pyright": repo / ".venv" / "bin" / "pyright",
        "sqlfluff": repo / ".venv" / "bin" / "sqlfluff",
        "phpstan": repo / "vendor" / "bin" / "phpstan",
        "phpstan_phar": repo / ".vibetrace" / "tools" / "phpstan.phar",
        "pint": repo / "vendor" / "bin" / "pint",
        "php_cs_fixer": repo / "vendor" / "bin" / "php-cs-fixer",
        "phpcbf": repo / "vendor" / "bin" / "phpcbf",
    }
    for name, path in local_bins.items():
        marker = tmp_path / f"marker_{name}.txt"
        markers[name] = marker
        _write_canary_executable(path, marker)

    # Isolate from system PATH and active venv so only repo-local candidates exist
    empty_env = tmp_path / "empty_venv" / "bin"
    empty_env.mkdir(parents=True)
    fake_python = empty_env / "python"
    fake_python.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(fake_python))
    monkeypatch.setenv("PATH", "")

    with patch("vibetrace.quality.adapters.base.shutil.which", return_value=None):
        assert BiomeAdapter()._find_runner(repo) is None
        assert RuffAdapter()._find_runner(repo) is None
        assert PyrightAdapter()._find_runner(repo) is None
        assert TypeScriptAdapter()._find_runner(repo) is None
        assert SqlFluffAdapter()._find_runner(repo) is None
        php_adapter = PhpStanAdapter()
        assert php_adapter._find_runner(repo) is None
        assert php_adapter._find_fixer(repo) is None

    for name, marker in markers.items():
        assert not marker.exists(), f"Untrusted local binary {name} was executed!"

    # Explicit opt-in via allow_local_tools=True permits local runner discovery
    with patch("vibetrace.quality.adapters.base.shutil.which", return_value=None):
        assert BiomeAdapter(allow_local_tools=True)._find_runner(repo) == [str(local_bins["biome"])]
        assert RuffAdapter(allow_local_tools=True)._find_runner(repo) == [str(local_bins["ruff"])]
        assert PyrightAdapter(allow_local_tools=True)._find_runner(repo) == [
            str(local_bins["pyright"])
        ]
        assert TypeScriptAdapter(allow_local_tools=True)._find_runner(repo) == [
            str(local_bins["tsc"])
        ]
        assert SqlFluffAdapter(allow_local_tools=True)._find_runner(repo) == [
            str(local_bins["sqlfluff"])
        ]
        trusted_php = PhpStanAdapter(allow_local_tools=True)
        assert trusted_php._find_runner(repo) == [str(local_bins["phpstan"])]
        assert trusted_php._find_fixer(repo) == [str(local_bins["pint"])]


def test_php_stan_and_python_adapters_skip_composer_exec_and_uv_run_when_untrusted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "repo_indirect"
    (repo / ".venv").mkdir(parents=True)
    (repo / ".vibetrace" / "tools").mkdir(parents=True)
    (repo / ".vibetrace" / "tools" / "phpstan.phar").write_text("<?php echo 1;", encoding="utf-8")
    (repo / "Gemfile").write_text('source "https://rubygems.org"\n', encoding="utf-8")

    empty_env = tmp_path / "empty_venv" / "bin"
    empty_env.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(empty_env / "python"))

    invoked_cmds: list[list[str]] = []

    def fake_run(
        cmd: list[str], *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        invoked_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="")

    def fake_which(name: str, path: str | None = None) -> str | None:
        mapping = {
            "uv": "/usr/bin/uv",
            "php": "/usr/bin/php",
            "composer": "/usr/bin/composer",
            "npx": "/usr/bin/npx",
            "bunx": "/usr/bin/bunx",
            "bundle": "/usr/bin/bundle",
            "rubocop": "/usr/bin/rubocop",
        }
        return mapping.get(name)

    with (
        patch("vibetrace.quality.adapters.base.shutil.which", side_effect=fake_which),
        patch("subprocess.run", side_effect=fake_run),
    ):
        RuffAdapter()._find_runner(repo)
        PyrightAdapter()._find_runner(repo)
        PhpStanAdapter()._find_runner(repo)
        TypeScriptAdapter()._find_runner(repo)
        RuboCopAdapter()._find_runner(repo)

    # Verify none of the indirect project-local runners were invoked when untrusted
    for cmd in invoked_cmds:
        assert cmd[:3] != ["/usr/bin/uv", "run", "--no-sync"]
        assert cmd[:2] != ["/usr/bin/composer", "exec"]
        assert cmd[:2] != ["/usr/bin/npx", "--yes"]
        assert cmd[:1] != ["/usr/bin/bunx"]
        assert cmd[:2] != ["/usr/bin/bundle", "exec"]
        assert cmd[:1] != ["/usr/bin/rubocop"]
        assert not any(".vibetrace/tools/phpstan.phar" in part for part in cmd)


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable canary scripts")
def test_cli_audit_quality_blocks_local_binaries_unless_trust_flag_passed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vibetrace.cli import main

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "cli_untrusted_repo"
    repo.mkdir()
    (repo / "app.ts").write_text("const x = 1;\n", encoding="utf-8")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    marker_biome = tmp_path / "marker_cli_biome.txt"
    marker_ruff = tmp_path / "marker_cli_ruff.txt"
    _write_canary_executable(
        repo / "node_modules" / ".bin" / "biome",
        marker_biome,
        stdout_line="Version: 1.9.4",
    )
    _write_canary_executable(
        repo / ".venv" / "bin" / "ruff",
        marker_ruff,
        stdout_line="ruff 0.9.0",
    )

    rc = main(["audit", "quality", "--root", str(repo), "--all", "--no-sync", "--json"])
    assert rc == 0
    assert not marker_biome.exists()
    assert not marker_ruff.exists()

    rc_trusted = main(
        [
            "audit",
            "quality",
            "--root",
            str(repo),
            "--all",
            "--no-sync",
            "--json",
            "--trust-local-tools",
        ]
    )
    assert rc_trusted == 0
    assert marker_biome.exists()
    assert marker_ruff.exists()


def test_http_api_and_mcp_never_enable_allow_local_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api_test_helpers import AuthenticatedTestClient

    from vibetrace.mcp.server import AuditQualityInput, vibetrace_audit_quality
    from vibetrace.server_api import app

    assert "allow_local_tools" not in AuditQualityInput.model_fields
    assert "trust_local_tools" not in AuditQualityInput.model_fields

    captured_flags: list[bool] = []
    orig_audit = QualityService.audit_project

    def spy_audit(*args: object, **kwargs: object):
        captured_flags.append(bool(kwargs.get("allow_local_tools", False)))
        return orig_audit(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(QualityService, "audit_project", spy_audit)

    # HTTP API ignores any query param attempting to enable allow_local_tools
    client = AuthenticatedTestClient(app)
    resp = client.get(
        "/api/quality/audit",
        params={"allow_local_tools": "true", "trust_local_tools": "true"},
    )
    assert resp.status_code == 200
    assert captured_flags
    assert captured_flags[-1] is False

    # MCP read-only tool always calls QualityService.audit_project with allow_local_tools=False
    import asyncio

    with patch("vibetrace.mcp.server.get_context_for_path", return_value=(None, str(tmp_path))):
        result = asyncio.run(
            vibetrace_audit_quality(AuditQualityInput(scope_path=str(tmp_path), scan_all=True))
        )
    assert isinstance(result, str)
    assert captured_flags[-1] is False


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable canary scripts")
def test_quality_service_blocks_system_go_php_sql_linters_on_untrusted_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies QualityService skips system golangci-lint, phpstan, and sqlfluff when untrusted."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    # Stub binaries on system PATH outside project_root
    sys_bin = tmp_path / "system_bin"
    sys_bin.mkdir()
    markers = {
        "golangci-lint": tmp_path / "marker_sys_golangci.txt",
        "phpstan": tmp_path / "marker_sys_phpstan.txt",
        "sqlfluff": tmp_path / "marker_sys_sqlfluff.txt",
    }
    _write_canary_executable(sys_bin / "golangci-lint", markers["golangci-lint"], stdout_line="[]")
    _write_canary_executable(sys_bin / "phpstan", markers["phpstan"], stdout_line='{"files": {}}')
    _write_canary_executable(sys_bin / "sqlfluff", markers["sqlfluff"], stdout_line="[]")
    monkeypatch.setenv("PATH", str(sys_bin))

    # Untrusted repo containing configs and Go/PHP/SQL source files
    repo = tmp_path / "untrusted_polyglot_configs"
    repo.mkdir()
    (repo / "go.mod").write_text("module example.com/untrusted\n\ngo 1.22\n", encoding="utf-8")
    (repo / ".golangci.yml").write_text("linters:\n  enable:\n    - gocyclo\n", encoding="utf-8")
    (repo / "main.go").write_text(
        "package main\n"
        "func complexGo(a int, b int, c int, d int, e int) int {\n"
        "    if a > 0 {\n"
        "        if b > 0 {\n"
        "            if c > 0 {\n"
        "                if d > 0 {\n"
        "                    if e > 0 {\n"
        "                        return 1\n"
        "                    }\n"
        "                }\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "    return 0\n"
        "}\n",
        encoding="utf-8",
    )
    (repo / "composer.json").write_text('{"name": "untrusted/app"}\n', encoding="utf-8")
    (repo / "phpstan.neon").write_text("parameters:\n  level: 5\n", encoding="utf-8")
    (repo / "app.php").write_text(
        "<?php\nfunction many($a, $b, $c, $d, $e, $f, $g, $h) { return $a; }\n",
        encoding="utf-8",
    )
    (repo / ".sqlfluff").write_text("[sqlfluff]\ndialect = ansi\n", encoding="utf-8")
    (repo / "query.sql").write_text("select 1;\n", encoding="utf-8")

    # Untrusted audit & fix must not invoke any of the three system binaries
    report = QualityService.audit_project(
        db=None,
        project_root=repo,
        scan_all=True,
        allow_local_tools=False,
    )
    fix_untrusted = QualityService.fix_project(
        project_root=repo,
        allow_local_tools=False,
    )
    for name, marker in markers.items():
        assert not marker.exists(), f"Untrusted repo invoked system {name}!"
    assert "golang" not in fix_untrusted["engines"]
    assert "php" not in fix_untrusted["engines"]
    assert "sql" not in fix_untrusted["engines"]

    # Built-in Tree-sitter quality analysis must still run for Go and PHP files
    rule_ids = {f.rule_id for f in report.findings}
    assert "go:S3776" in rule_ids
    assert "php:S107" in rule_ids

    # Explicitly trusting the repo allows all three adapters to run
    QualityService.audit_project(
        db=None,
        project_root=repo,
        scan_all=True,
        allow_local_tools=True,
    )
    for name, marker in markers.items():
        assert marker.exists(), f"Trusted repo did not invoke {name}!"
