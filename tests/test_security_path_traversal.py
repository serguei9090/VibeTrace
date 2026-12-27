"""Regression tests confining security audit file paths to project root (CWE-22)."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.models import Node
from vibetrace.security.ast_scanner import AstSecurityScanner
from vibetrace.security.iac_scanner import IacScanner
from vibetrace.security.models import Severity
from vibetrace.security.rule_sync import DeclarativeRule, RuleCatalogManager
from vibetrace.security.service import SecurityService
from vibetrace.server_api import app, get_api_token

CANARY_MARKER = "CANARY_MARKER_12345"
CANARY_CODE = f'def canary_fn(x):\n    return eval("{CANARY_MARKER}")\n'
IAC_CANARY = "FROM python:latest\nENV SECRET_TOKEN=CANARY_IAC_SECRET_98765\n"


def _make_workspace(tmp_path: Path) -> tuple[Path, Path, Path, Path | None, IndexerDB]:
    """Create project root, parent canary, sibling prefix-collision canary, and symlink."""
    proj = tmp_path / "proj"
    proj.mkdir()
    sub = proj / "sub"
    sub.mkdir()

    # In-root files
    (proj / "app.py").write_text("def ok(x):\n    return eval(x)\n", encoding="utf-8")
    (sub / "nested.py").write_text(
        "import os\ndef run(cmd):\n    os.system(cmd)\n", encoding="utf-8"
    )

    # Outside canary in parent directory
    outside = tmp_path / "outside_canary.py"
    outside.write_text(CANARY_CODE, encoding="utf-8")

    # Sibling directory with matching prefix (/tmp/.../proj-other vs /tmp/.../proj)
    sibling = tmp_path / "proj-other"
    sibling.mkdir()
    sibling_canary = sibling / "sibling_canary.py"
    sibling_canary.write_text(CANARY_CODE, encoding="utf-8")

    # Symlink inside project_root pointing outside
    symlink_path: Path | None = proj / "escape_link.py"
    try:
        os.symlink(outside, symlink_path)
    except OSError:
        symlink_path = None

    db = IndexerDB(str(proj / ".vibetrace" / "test.db"))
    db.upsert_node(
        Node(
            id="n_app",
            name="ok",
            qualified_name="ok",
            kind="function",
            file_path="app.py",
            start_line=1,
            end_line=2,
        )
    )
    db.upsert_node(
        Node(
            id="n_nested",
            name="run",
            qualified_name="sub.nested.run",
            kind="function",
            file_path="sub/nested.py",
            start_line=2,
            end_line=3,
        )
    )
    return proj, outside, sibling_canary, symlink_path, db


def _escape_variants(outside: Path, sibling_canary: Path, symlink_path: Path | None) -> list[str]:
    variants = [
        "../outside_canary.py",
        r"..\outside_canary.py",
        "sub/../../outside_canary.py",
        str(outside),
        "../proj-other/sibling_canary.py",
        str(sibling_canary),
    ]
    if symlink_path is not None:
        variants.append("escape_link.py")
    return variants


def test_security_service_rejects_escaping_file_filter(tmp_path: Path):
    proj, outside, sibling_canary, symlink_path, db = _make_workspace(tmp_path)

    for bad_filter in _escape_variants(outside, sibling_canary, symlink_path):
        with pytest.raises(ValueError, match="escapes project root"):
            SecurityService.audit_project(
                db=db,
                project_root=proj,
                file_filter=bad_filter,
                check_dependencies=False,
                analyze_taint=False,
                enable_trivy=False,
                enable_semgrep=False,
            )


def test_security_service_ignores_escaping_file_list_entries(tmp_path: Path):
    proj, outside, sibling_canary, symlink_path, db = _make_workspace(tmp_path)
    mixed_list = [*_escape_variants(outside, sibling_canary, symlink_path), "app.py"]

    report = SecurityService.audit_project(
        db=db,
        project_root=proj,
        file_list=mixed_list,
        check_dependencies=False,
        analyze_taint=False,
        enable_trivy=False,
        enable_semgrep=False,
    )
    assert report.total_findings >= 1
    assert all(f.file_path == "app.py" for f in report.findings)
    assert CANARY_MARKER not in report.model_dump_json()


def test_security_service_allows_valid_relative_dir_and_absolute_in_root_paths(tmp_path: Path):
    proj, _outside, _sibling, _symlink, db = _make_workspace(tmp_path)

    # Relative file path
    rel_report = SecurityService.audit_project(
        db=db,
        project_root=proj,
        file_filter="app.py",
        check_dependencies=False,
        analyze_taint=False,
        enable_trivy=False,
        enable_semgrep=False,
    )
    assert any(f.file_path == "app.py" and f.cwe_id == "CWE-95" for f in rel_report.findings)

    # Directory prefix
    dir_report = SecurityService.audit_project(
        db=db,
        project_root=proj,
        file_filter="sub",
        check_dependencies=False,
        analyze_taint=False,
        enable_trivy=False,
        enable_semgrep=False,
    )
    assert any(f.file_path == "sub/nested.py" and f.cwe_id == "CWE-78" for f in dir_report.findings)

    # Absolute path inside project_root
    abs_report = SecurityService.audit_project(
        db=db,
        project_root=proj,
        file_filter=str(proj / "app.py"),
        check_dependencies=False,
        analyze_taint=False,
        enable_trivy=False,
        enable_semgrep=False,
    )
    assert any(f.file_path == "app.py" and f.cwe_id == "CWE-95" for f in abs_report.findings)


def test_ast_scanner_blocks_escaping_paths(tmp_path: Path):
    proj, outside, sibling_canary, symlink_path, _db = _make_workspace(tmp_path)

    for bad_path in _escape_variants(outside, sibling_canary, symlink_path):
        assert AstSecurityScanner.scan_file(bad_path, proj) == []

    # Valid in-root file still scans normally
    findings = AstSecurityScanner.scan_file("app.py", proj)
    assert any(f.cwe_id == "CWE-95" for f in findings)


def test_rule_catalog_scanner_blocks_escaping_paths(tmp_path: Path):
    proj, outside, sibling_canary, symlink_path, _db = _make_workspace(tmp_path)
    rules = [
        DeclarativeRule(
            id="test-eval-rule",
            cwe_id="CWE-95",
            severity=Severity.CRITICAL,
            title="Test eval rule",
            message="eval detected",
            pattern=r"\beval\(",
            languages=("py",),
        )
    ]

    for bad_path in _escape_variants(outside, sibling_canary, symlink_path):
        assert RuleCatalogManager.scan_file_with_rules(bad_path, proj, rules) == []

    # Valid in-root file still scans normally
    findings = RuleCatalogManager.scan_file_with_rules("app.py", proj, rules)
    assert len(findings) == 1
    assert findings[0].rule_id == "test-eval-rule"


def test_iac_scanner_blocks_escaping_paths(tmp_path: Path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "Dockerfile").write_text("FROM python:latest\n", encoding="utf-8")

    outside_df = tmp_path / "Dockerfile"
    outside_df.write_text(IAC_CANARY, encoding="utf-8")

    sibling = tmp_path / "proj-other"
    sibling.mkdir()
    sibling_df = sibling / "Dockerfile"
    sibling_df.write_text(IAC_CANARY, encoding="utf-8")

    link_df: Path | None = proj / "Dockerfile.escape"
    try:
        os.symlink(outside_df, link_df)
    except OSError:
        link_df = None

    bad_filters = [
        "../Dockerfile",
        r"..\Dockerfile",
        str(outside_df),
        "../proj-other/Dockerfile",
        str(sibling_df),
    ]
    if link_df is not None:
        bad_filters.append("Dockerfile.escape")

    for bad_filter in bad_filters:
        assert IacScanner.scan_project(proj, file_filter=bad_filter) == []

    # Full-project discovery must also skip symlink pointing outside project_root
    all_findings = IacScanner.scan_project(proj)
    assert all(f.file_path == "Dockerfile" for f in all_findings)
    assert all(
        "CANARY_IAC_SECRET_98765" not in (f.non_compliant_snippet or "") for f in all_findings
    )


def test_rest_api_security_audit_and_remediate_reject_path_traversal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    proj, outside, sibling_canary, symlink_path, db = _make_workspace(tmp_path)
    token = "test-traversal-token"
    monkeypatch.setenv("VIBETRACE_API_TOKEN", token)
    headers = {"Authorization": f"Bearer {token}"}

    with (
        patch("vibetrace.server_api.db", db),
        patch("vibetrace.server_api.project_root", proj),
    ):
        client = TestClient(app, base_url="http://127.0.0.1")

        # Exact verification scenario from security audit
        resp = client.get(
            "/api/security/audit",
            params={
                "file_path": "../outside_canary.py",
                "skip_deps": "true",
                "no_taint": "true",
                "skip_trivy": "true",
                "skip_semgrep": "true",
            },
            headers=headers,
        )
        assert resp.status_code == 400
        assert CANARY_MARKER not in resp.text

        # All escaping variants rejected with HTTP 400 on both GET /audit and POST /remediate
        for bad_path in _escape_variants(outside, sibling_canary, symlink_path):
            r_audit = client.get(
                "/api/security/audit",
                params={
                    "file_path": bad_path,
                    "skip_deps": "true",
                    "no_taint": "true",
                    "skip_trivy": "true",
                    "skip_semgrep": "true",
                },
                headers=headers,
            )
            assert r_audit.status_code == 400, (
                f"Expected 400 for {bad_path}, got {r_audit.status_code}"
            )
            assert CANARY_MARKER not in r_audit.text

            r_rem = client.post(
                "/api/security/remediate",
                json={"file_path": bad_path},
                headers=headers,
            )
            assert r_rem.status_code == 400, f"Expected 400 for {bad_path}, got {r_rem.status_code}"
            assert CANARY_MARKER not in r_rem.text

        # Valid in-root file still succeeds with HTTP 200
        ok_resp = client.get(
            "/api/security/audit",
            params={
                "file_path": "app.py",
                "skip_deps": "true",
                "no_taint": "true",
                "skip_trivy": "true",
                "skip_semgrep": "true",
            },
            headers=headers,
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["total_findings"] >= 1
        assert CANARY_MARKER not in ok_resp.text


@pytest.mark.asyncio
async def test_mcp_security_tools_reject_path_traversal(tmp_path: Path):
    from vibetrace.mcp.schemas import AuditSecurityInput, RemediateVulnerabilityInput
    from vibetrace.mcp.server import (
        vibetrace_audit_security,
        vibetrace_remediate_vulnerability,
    )

    proj, _outside, _sibling, _symlink, db = _make_workspace(tmp_path)

    with patch("vibetrace.mcp.server.get_context_for_path", return_value=(db, proj)):
        audit_res = await vibetrace_audit_security(
            AuditSecurityInput(
                file_path="../outside_canary.py",
                skip_deps=True,
                no_taint=True,
                skip_trivy=True,
                skip_semgrep=True,
            )
        )
        assert "escapes project root" in audit_res
        assert CANARY_MARKER not in audit_res

        remediate_res = await vibetrace_remediate_vulnerability(
            RemediateVulnerabilityInput(file_path="../outside_canary.py")
        )
        assert "escapes project root" in remediate_res
        assert CANARY_MARKER not in remediate_res


def test_default_api_token_helper_smoke():
    assert isinstance(get_api_token(), str)
