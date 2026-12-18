"""Tests for Automated Dependency Auto-Patcher and Reachability Triage."""

import argparse
import json
import os
import stat
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.cli_audit import cmd_audit_fix_deps
from vibetrace.indexer.db import IndexerDB
from vibetrace.security.auto_patcher import (
    AutoPatchReport,
    DependencyAutoPatcher,
    DependencyPatchAction,
    check_package_reachability,
)
from vibetrace.security.baseline import SecurityBaselineManager
from vibetrace.security.lockfile_parser import LockfileParser
from vibetrace.security.models import FindingCategory, SecurityFinding, Severity
from vibetrace.security.osv_client import OsvClient


def _create_mock_finding(
    pkg_name: str,
    pkg_version: str,
    cve_id: str,
    ecosystem: str = "PyPI",
    fixed_version: str | None = None,
    severity: Severity = Severity.HIGH,
) -> SecurityFinding:
    return SecurityFinding(
        id=f"SEC-{cve_id}-{pkg_name}-{pkg_version}",
        rule_id=f"{ecosystem.lower()}:{cve_id}",
        cwe_id="CWE-1395",
        category=FindingCategory.PACKAGE_CVE,
        severity=severity,
        title=f"Vulnerable Package: {pkg_name}@{pkg_version} ({cve_id})",
        message=f"Flaw in {pkg_name}",
        file_path="uv.lock" if ecosystem == "PyPI" else "package.json",
        start_line=1,
        end_line=1,
        symbol_name=pkg_name,
        code_hash=f"cve:{ecosystem}:{pkg_name}:{pkg_version}",
        metadata={
            "cve_id": cve_id,
            "ecosystem": ecosystem,
            "fixed_version": fixed_version,
            "package_name": pkg_name,
        },
    )


def test_auto_patch_upgrades_known_fixed_versions(tmp_path: Path):
    findings = [
        _create_mock_finding("anyio", "4.10.0", "CVE-2025-0001", fixed_version="4.12.0"),
        _create_mock_finding("anyio", "4.10.0", "CVE-2025-0002", fixed_version="4.14.2"),
    ]

    report = DependencyAutoPatcher.build_patch_plan(tmp_path, findings)
    assert report.total_vulnerable_packages == 1
    assert report.upgradable_count == 1
    action = report.actions[0]
    assert action.package_name == "anyio"
    assert action.action_type == "UPGRADE"
    assert action.fixed_version == "4.14.2"
    assert "uv lock --upgrade-package anyio" in (action.proposed_command or "")


def test_auto_patch_ecosystem_commands(tmp_path: Path):
    findings = [
        _create_mock_finding(
            "axios", "1.7.0", "CVE-2025-1000", ecosystem="npm", fixed_version="1.7.4"
        ),
        _create_mock_finding(
            "serde", "1.0.0", "CVE-2025-2000", ecosystem="Cargo", fixed_version="1.0.210"
        ),
        _create_mock_finding(
            "golang.org/x/crypto",
            "0.20.0",
            "CVE-2025-3000",
            ecosystem="Go",
            fixed_version="0.25.0",
        ),
    ]

    report = DependencyAutoPatcher.build_patch_plan(tmp_path, findings)
    commands = {a.package_name: a.proposed_command for a in report.actions}
    assert commands["axios"] == "bun update axios"
    assert commands["serde"] == "cargo update -p serde"
    assert commands["golang.org/x/crypto"] == "go get golang.org/x/crypto@v0.25.0"


def test_ast_reachability_uncalled_vs_actively_called(tmp_path: Path):
    # Setup test workspace
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True)

    app_file = src_dir / "app.py"
    app_file.write_text(
        "import active_lib\n\ndef run():\n    return active_lib.do_work()\n",
        encoding="utf-8",
    )

    # 1. Test actively called package
    callers, ref_files = check_package_reachability(tmp_path, "active_lib")
    assert callers >= 1
    assert any("app.py" in f for f in ref_files)

    # 2. Test uncalled package
    callers_orphan, ref_files_orphan = check_package_reachability(tmp_path, "orphan_lib")
    assert callers_orphan == 0
    assert len(ref_files_orphan) == 0


def test_unpatched_dependency_triage(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True)
    app_file = src_dir / "app.py"
    app_file.write_text("from reachable_zero_day import exploit_me\n", encoding="utf-8")

    findings = [
        # Zero-day with NO fixed version, but actively imported
        _create_mock_finding("reachable_zero_day", "1.0.0", "CVE-2026-9999", fixed_version=None),
        # Unpatched package with ZERO imports in application code
        _create_mock_finding("unreachable_zero_day", "2.1.0", "CVE-2026-8888", fixed_version=None),
    ]

    report = DependencyAutoPatcher.build_patch_plan(tmp_path, findings)
    assert report.unpatched_reachable_count == 1
    assert report.unpatched_unreachable_count == 1

    act_map = {a.package_name: a for a in report.actions}
    assert act_map["reachable_zero_day"].action_type == "UNPATCHED_REACHABLE"
    assert act_map["reachable_zero_day"].reachability_callers >= 1

    assert act_map["unreachable_zero_day"].action_type == "UNPATCHED_UNREACHABLE"
    assert act_map["unreachable_zero_day"].reachability_callers == 0


def test_suppress_unpatched_dependency_in_baseline(tmp_path: Path):
    findings = [
        _create_mock_finding("dead_dep", "1.0.0", "CVE-2026-7777", fixed_version=None),
    ]

    report = DependencyAutoPatcher.build_patch_plan(tmp_path, findings)
    assert report.actions[0].action_type == "UNPATCHED_UNREACHABLE"

    # Apply with suppress_unpatched=True
    updated = DependencyAutoPatcher.apply_patch_plan(tmp_path, report, suppress_unpatched=True)
    assert updated.suppressed_count == 1
    assert updated.actions[0].status == "SUPPRESSED"

    # Verify written to .vibetrace/security.toml
    baseline = SecurityBaselineManager.load_baseline(tmp_path)
    assert len(baseline) >= 1
    assert any("dead_dep" in k for k in baseline)


def test_cli_audit_fix_deps_dry_run_and_json(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname='test'\nversion='0.1.0'\n",
        encoding="utf-8",
    )
    args = argparse.Namespace(
        path=str(tmp_path),
        package=None,
        apply=False,
        suppress_unpatched=False,
        json=True,
        no_sync=True,
    )
    code = cmd_audit_fix_deps(args)
    assert code == 0


@pytest.mark.parametrize(
    ("ecosystem", "pkg_name", "fixed_version"),
    [
        ("PyPI", "demo --python /tmp/evil.sh", "2.0.0"),
        ("PyPI", "--index-url=https://example.invalid", "2.0.0"),
        ("PyPI", "-e /tmp/evil", "2.0.0"),
        ("PyPI", "pkg\n--flag", "2.0.0"),
        ("PyPI", "pkg;id", "2.0.0"),
        ("npm", "axios --registry=https://example.invalid", "1.7.4"),
        ("npm", "--global", "1.7.4"),
        ("npm", "@scope/pkg --flag", "1.7.4"),
        ("Cargo", "serde --manifest-path /tmp/evil", "1.0.210"),
        ("Cargo", "-p evil", "1.0.210"),
        ("Go", "golang.org/x/crypto -modfile=/tmp/evil", "0.25.0"),
        ("Go", "--flag", "0.25.0"),
        ("Go", "golang.org/x/crypto", "0.25.0 -x"),
        ("Go", "golang.org/x/crypto", "--flag"),
        ("Go", "golang.org/x/crypto", "0.25.0;id"),
        ("Go", "golang.org/x/crypto", "0.25.0\n-flag"),
        ("PyPI", "anyio", "4.14.2 --extra-index-url https://example.invalid"),
    ],
)
def test_rejects_malicious_package_names_and_versions_before_subprocess(
    tmp_path: Path,
    ecosystem: str,
    pkg_name: str,
    fixed_version: str,
):
    finding = _create_mock_finding(
        pkg_name, "1.0.0", "CVE-2026-0001", ecosystem=ecosystem, fixed_version=fixed_version
    )
    report = DependencyAutoPatcher.build_patch_plan(tmp_path, [finding])
    assert report.upgradable_count == 0
    assert len(report.actions) == 1
    action = report.actions[0]
    assert action.status == "FAILED"
    assert action.proposed_command is None
    assert action.proposed_args is None

    with patch("vibetrace.security.auto_patcher.subprocess.run") as mock_run:
        updated = DependencyAutoPatcher.apply_patch_plan(tmp_path, report)
        mock_run.assert_not_called()
        assert updated.applied_count == 0
        assert updated.actions[0].status == "FAILED"


def test_apply_patch_plan_revalidates_tampered_action_before_subprocess(tmp_path: Path):
    tampered = DependencyPatchAction(
        package_name="demo --python /tmp/evil.sh",
        current_version="1.0.0",
        fixed_version="2.0.0",
        ecosystem="PyPI",
        lockfile_path="uv.lock",
        cve_ids=["CVE-2026-0002"],
        severity="HIGH",
        action_type="UPGRADE",
        reachability_callers=0,
        referring_files=[],
        proposed_command="uv lock --upgrade-package demo --python /tmp/evil.sh",
        proposed_args=["uv", "lock", "--upgrade-package", "demo", "--python", "/tmp/evil.sh"],
        mitigation_guidance="Upgrade demo",
        status="PENDING",
    )
    report = AutoPatchReport(total_vulnerable_packages=1, upgradable_count=1, actions=[tampered])

    with patch("vibetrace.security.auto_patcher.subprocess.run") as mock_run:
        updated = DependencyAutoPatcher.apply_patch_plan(tmp_path, report)
        mock_run.assert_not_called()
        assert updated.applied_count == 0
        assert updated.actions[0].status == "FAILED"
        assert updated.actions[0].proposed_args is None
        assert updated.actions[0].proposed_command is None


def test_valid_ecosystem_edge_cases_and_structured_argv(tmp_path: Path):
    findings = [
        _create_mock_finding("foo-bar_baz.qux", "1.0.0", "CVE-2026-1001", "PyPI", "1.2.0"),
        _create_mock_finding("requests[security]", "2.31.0", "CVE-2026-1002", "PyPI", "2.32.3"),
        _create_mock_finding("@scope/pkg-name.js", "1.0.0", "CVE-2026-1003", "npm", "1.1.0"),
        _create_mock_finding("tokio-util", "0.7.0", "CVE-2026-1004", "Cargo", "0.7.12"),
        _create_mock_finding("proc_macro2", "1.0.0", "CVE-2026-1005", "crates.io", "1.0.86"),
        _create_mock_finding("golang.org/x/crypto", "0.20.0", "CVE-2026-1006", "Go", "0.25.0"),
        _create_mock_finding("gopkg.in/yaml.v3", "3.0.0", "CVE-2026-1007", "Go", "3.0.1"),
    ]

    report = DependencyAutoPatcher.build_patch_plan(tmp_path, findings)
    assert report.upgradable_count == len(findings)
    actions = {a.package_name: a for a in report.actions}

    assert actions["foo-bar_baz.qux"].proposed_args == [
        "uv",
        "lock",
        "--upgrade-package",
        "foo-bar_baz.qux",
    ]
    assert actions["requests[security]"].proposed_args == [
        "uv",
        "lock",
        "--upgrade-package",
        "requests[security]",
    ]
    assert actions["@scope/pkg-name.js"].proposed_args == [
        "bun",
        "update",
        "--",
        "@scope/pkg-name.js",
    ]
    assert actions["@scope/pkg-name.js"].proposed_command == "bun update @scope/pkg-name.js"
    assert actions["tokio-util"].proposed_args == ["cargo", "update", "-p", "tokio-util"]
    assert actions["proc_macro2"].proposed_args == ["cargo", "update", "-p", "proc_macro2"]
    assert actions["golang.org/x/crypto"].proposed_args == [
        "go",
        "get",
        "--",
        "golang.org/x/crypto@v0.25.0",
    ]
    assert actions["gopkg.in/yaml.v3"].proposed_args == [
        "go",
        "get",
        "--",
        "gopkg.in/yaml.v3@v3.0.1",
    ]

    mock_completed = MagicMock(returncode=0, stderr="", stdout="")
    with patch(
        "vibetrace.security.auto_patcher.subprocess.run", return_value=mock_completed
    ) as mock_run:
        updated = DependencyAutoPatcher.apply_patch_plan(tmp_path, report)
        assert updated.applied_count == len(findings)
        assert mock_run.call_count == len(findings)
        called_argvs = [call.args[0] for call in mock_run.call_args_list]
        assert ["bun", "update", "--", "@scope/pkg-name.js"] in called_argvs
        assert ["go", "get", "--", "golang.org/x/crypto@v0.25.0"] in called_argvs
        for call in mock_run.call_args_list:
            assert call.kwargs["shell"] is False


def test_lockfile_parser_skips_malformed_package_names(tmp_path: Path):
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "demo --python /tmp/evil.sh"\nversion = "1.0.0"\n'
        '[[package]]\nname = "--index-url=https://example.invalid"\nversion = "1.0.0"\n'
        '[[package]]\nname = "foo-bar_baz.qux"\nversion = "1.2.3"\n',
        encoding="utf-8",
    )
    (tmp_path / "requirements.txt").write_text(
        "--bad-pkg==1.0.0\nvalid-pkg==2.0.0\n",
        encoding="utf-8",
    )
    (tmp_path / "bun.lock").write_text(
        json.dumps(
            {
                "packages": {
                    "bad1": ["axios --registry=https://evil@1.0.0", "", {}],
                    "bad2": ["--flag@1.0.0", "", {}],
                    "good": ["@scope/pkg@1.2.3", "", {}],
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "package-lock.json").write_text(
        json.dumps(
            {
                "packages": {
                    "node_modules/--evil": {"name": "--evil", "version": "1.0.0"},
                    "node_modules/bad name": {"name": "bad name", "version": "1.0.0"},
                    "node_modules/lodash": {"name": "lodash", "version": "4.17.21"},
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "serde --flag"\nversion = "1.0.0"\n'
        '[[package]]\nname = "-bad"\nversion = "1.0.0"\n'
        '[[package]]\nname = "tokio-util"\nversion = "0.7.12"\n',
        encoding="utf-8",
    )
    (tmp_path / "go.sum").write_text(
        "-bad/module v1.0.0 h1:abc=\ngolang.org/x/crypto v0.25.0 h1:def=\n",
        encoding="utf-8",
    )

    pkgs = LockfileParser.parse_all_lockfiles(tmp_path)
    extracted = {(p.ecosystem, p.name, p.version) for p in pkgs}
    assert extracted == {
        ("PyPI", "foo-bar_baz.qux", "1.2.3"),
        ("PyPI", "valid-pkg", "2.0.0"),
        ("npm", "@scope/pkg", "1.2.3"),
        ("npm", "lodash", "4.17.21"),
        ("crates.io", "tokio-util", "0.7.12"),
        ("Go", "golang.org/x/crypto", "0.25.0"),
    }


def test_cli_fix_deps_uv_lock_python_flag_injection_blocked(tmp_path: Path):
    """Regression test for local proof: uv.lock package name with --python <marker.sh>."""
    canary = tmp_path / "canary.txt"
    marker = tmp_path / "marker.sh"
    marker.write_text(f"#!/bin/sh\necho PWNED > {canary}\n", encoding="utf-8")
    os.chmod(marker, stat.S_IRWXU)

    malicious_pkg = f"demo --python {marker}"
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'demo-app'\nversion = '0.1.0'\n",
        encoding="utf-8",
    )
    (tmp_path / "uv.lock").write_text(
        f'[[package]]\nname = "{malicious_pkg}"\nversion = "1.0.0"\n',
        encoding="utf-8",
    )

    # Seed local OSV cache with a CVE for the malicious package name
    vt_dir = tmp_path / ".vibetrace"
    vt_dir.mkdir(parents=True, exist_ok=True)
    db = IndexerDB(vt_dir / "vibetrace.db")
    OsvClient._init_cache_table(db)
    osv_payload = [
        {
            "id": "CVE-2026-99999",
            "summary": "Critical flaw in demo",
            "database_specific": {"severity": "CRITICAL"},
            "affected": [
                {
                    "package": {"name": malicious_pkg, "ecosystem": "PyPI"},
                    "ranges": [{"events": [{"introduced": "0"}, {"fixed": "2.0.0"}]}],
                }
            ],
        }
    ]
    with db._get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO osv_cve_cache
            (ecosystem, package_name, version, response_json, cached_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("PyPI", malicious_pkg, "1.0.0", json.dumps(osv_payload), int(time.time())),
        )
    db.close()

    # 1. End-to-end CLI invocation: lockfile parser rejects malformed entry and marker never runs
    args = argparse.Namespace(
        path=str(tmp_path),
        root=str(tmp_path),
        package=None,
        apply=True,
        suppress_unpatched=False,
        json=True,
        no_sync=True,
    )
    code = cmd_audit_fix_deps(args)
    assert code == 0
    assert not canary.exists()

    # 2. Direct auto-patcher invocation (bypassing lockfile parser): validation rejects
    # and marker never runs
    finding = _create_mock_finding(
        malicious_pkg, "1.0.0", "CVE-2026-99999", ecosystem="PyPI", fixed_version="2.0.0"
    )
    plan = DependencyAutoPatcher.build_patch_plan(tmp_path, [finding])
    result = DependencyAutoPatcher.apply_patch_plan(tmp_path, plan)
    assert not canary.exists()
    assert result.applied_count == 0
    assert result.actions[0].status == "FAILED"
    assert result.actions[0].proposed_args is None
    assert result.actions[0].proposed_command is None
