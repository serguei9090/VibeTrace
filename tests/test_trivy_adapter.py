"""Unit tests for Trivy Security Adapter, container detection, and image audit integration."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from vibetrace.indexer.db import IndexerDB
from vibetrace.mcp.schemas import AuditSecurityInput
from vibetrace.security.adapters.trivy import TrivyAdapter, validate_image_tag
from vibetrace.security.models import Severity
from vibetrace.security.service import SecurityService
from vibetrace.skill_installer import initialize_workspace


def test_trivy_adapter_container_detection(tmp_path: Path):
    """Verifies detection of Dockerfile, Compose, and Kubernetes configurations."""
    assert not TrivyAdapter.has_container_configs(tmp_path)

    # 1. Dockerfile
    df = tmp_path / "Dockerfile"
    df.write_text("FROM alpine:3.19\nRUN apk add --no-cache curl\n", encoding="utf-8")
    assert TrivyAdapter.has_container_configs(tmp_path)
    df.unlink()

    # 2. docker-compose.yml
    dc = tmp_path / "docker-compose.yml"
    dc.write_text("services:\n  web:\n    image: nginx:latest\n", encoding="utf-8")
    assert TrivyAdapter.has_container_configs(tmp_path)
    dc.unlink()

    # 3. k8s directory
    k8s = tmp_path / "k8s"
    k8s.mkdir()
    assert TrivyAdapter.has_container_configs(tmp_path)


def test_trivy_adapter_graceful_when_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verifies that missing Trivy binary gracefully returns empty findings without error."""
    monkeypatch.setattr(shutil, "which", lambda cmd: None)
    assert not TrivyAdapter.is_available()

    assert TrivyAdapter.scan_filesystem(tmp_path) == []
    assert TrivyAdapter.scan_image("myapp:latest", tmp_path) == []


def test_trivy_sarif_ingestion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verifies parsing and translating Trivy SARIF outputs into VibeTrace SecurityFindings."""
    fake_sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Trivy",
                        "rules": [
                            {
                                "id": "CVE-2024-9999",
                                "shortDescription": {"text": "Vulnerability in libssl3"},
                                "properties": {"cwe": ["CWE-327"]},
                            }
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": "CVE-2024-9999",
                        "level": "error",
                        "message": {"text": "libssl3 before 3.0.13 has buffer overflow"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "usr/lib/libssl.so.3"},
                                    "region": {"startLine": 1, "endLine": 1},
                                }
                            }
                        ],
                    }
                ],
            }
        ],
    }

    class MockCompletedProcess:
        def __init__(self, stdout: str):
            self.stdout = stdout
            self.stderr = ""
            self.returncode = 0

    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/local/bin/trivy")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: MockCompletedProcess(json.dumps(fake_sarif)),
    )

    findings = TrivyAdapter.scan_filesystem(tmp_path)
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id in ("CVE-2024-9999", "trivy:CVE-2024-9999")
    assert f.cwe_id == "CWE-327"
    assert f.severity == Severity.HIGH
    assert f.metadata.get("scanner") == "trivy"
    assert f.metadata.get("trivy_scope") == "fs"


def test_trivy_image_scan_and_service_integration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verifies image scanning via Trivy and routing through SecurityService."""
    fake_sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Trivy",
                        "rules": [
                            {
                                "id": "CVE-2024-1111",
                                "shortDescription": {"text": "Alpine musl libc issue"},
                                "properties": {"cwe": ["CWE-78"]},
                            }
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": "CVE-2024-1111",
                        "level": "error",
                        "message": {"text": "musl DNS parsing vulnerability"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "."},
                                    "region": {"startLine": 1, "endLine": 1},
                                }
                            }
                        ],
                    }
                ],
            }
        ],
    }

    class MockCompletedProcess:
        def __init__(self, stdout: str):
            self.stdout = stdout
            self.stderr = ""
            self.returncode = 0

    monkeypatch.setattr(shutil, "which", lambda cmd: "trivy")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: MockCompletedProcess(json.dumps(fake_sarif)),
    )

    ctx = tmp_path / ".vibetrace"
    ctx.mkdir(parents=True, exist_ok=True)
    db = IndexerDB(str(ctx / "vibetrace.db"))

    # Test audit_project with image_tag
    report = SecurityService.audit_project(
        db,
        tmp_path,
        check_dependencies=False,
        image_tag="alpine:3.19",
    )
    trivy_findings = [f for f in report.findings if f.metadata.get("scanner") == "trivy"]
    assert len(trivy_findings) == 1
    tf = trivy_findings[0]
    assert tf.file_path == "image:alpine:3.19"
    assert tf.metadata.get("image_tag") == "alpine:3.19"

    # Test with enable_trivy=False (skipped)
    report_skip = SecurityService.audit_project(
        db,
        tmp_path,
        check_dependencies=False,
        image_tag="alpine:3.19",
        enable_trivy=False,
    )
    trivy_skipped = [f for f in report_skip.findings if f.metadata.get("scanner") == "trivy"]
    assert len(trivy_skipped) == 0


def test_workspace_init_container_detection(tmp_path: Path):
    """Verifies initialize_workspace detects container artifacts and returns metadata."""
    (tmp_path / "Dockerfile").write_text("FROM alpine\n", encoding="utf-8")
    res = initialize_workspace(tmp_path, no_index=True)
    assert res["has_containers"] is True
    assert "trivy_available" in res


@pytest.mark.parametrize(
    "valid_tag",
    [
        "alpine",
        "alpine:3.19",
        "ghcr.io/org/app:v1.2",
        "localhost:5000/app:latest",
        "repo/app@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "registry.example.com:8443/org/my_app-1:v1.2.3-alpine",
    ],
)
def test_validate_image_tag_accepts_valid_references(valid_tag: str):
    """Valid OCI container image references pass validation unchanged."""
    assert validate_image_tag(valid_tag) == valid_tag


@pytest.mark.parametrize(
    "invalid_tag",
    [
        "",
        "   ",
        "--output=/tmp/canary",
        "-c",
        "-",
        " --output=/tmp/canary",
        "\t--output=/tmp/canary",
        "alpine:3.19 --output=/tmp/canary",
        "alpine:3.19\n--output=/tmp/canary",
        "alpine\x00:3.19",
        "../etc/passwd",
        "repo/../app:latest",
        "alpine:3.19;id",
        "a" * 257,
    ],
)
def test_validate_image_tag_rejects_invalid_and_option_like_inputs(invalid_tag: str):
    """Invalid, empty, whitespace, control-char, and option-like tags raise ValueError."""
    with pytest.raises(ValueError, match="Invalid image_tag"):
        validate_image_tag(invalid_tag)


def test_trivy_scan_image_inserts_option_separator_and_rejects_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """TrivyAdapter.scan_image inserts '--' before image_tag and rejects flags before subprocess."""
    captured_cmds: list[list[str]] = []

    class MockCompletedProcess:
        stdout = ""
        stderr = ""
        returncode = 0

    def _fake_run(cmd, *args, **kwargs):
        captured_cmds.append(list(cmd))
        return MockCompletedProcess()

    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/local/bin/trivy")
    monkeypatch.setattr(subprocess, "run", _fake_run)

    # Valid tag invokes trivy with '--' immediately preceding the image tag
    TrivyAdapter.scan_image("ghcr.io/org/app:v1.2", tmp_path)
    assert captured_cmds == [
        ["trivy", "image", "--format", "sarif", "-q", "--", "ghcr.io/org/app:v1.2"]
    ]

    # Option-like tag raises ValueError and does not invoke subprocess.run
    captured_cmds.clear()
    with pytest.raises(ValueError, match="Invalid image_tag"):
        TrivyAdapter.scan_image("--output=/tmp/canary", tmp_path)
    assert captured_cmds == []

    # Invalid tag still raises ValueError even when trivy is unavailable
    monkeypatch.setattr(shutil, "which", lambda cmd: None)
    with pytest.raises(ValueError, match="Invalid image_tag"):
        TrivyAdapter.scan_image("-c", tmp_path)


def test_mcp_audit_security_input_validates_image_tag():
    """AuditSecurityInput accepts None/valid tags and rejects flags or whitespace-padded tags."""
    assert AuditSecurityInput().image_tag is None
    assert AuditSecurityInput(image_tag=None).image_tag is None
    assert AuditSecurityInput(image_tag="alpine:3.19").image_tag == "alpine:3.19"
    assert (
        AuditSecurityInput(image_tag="localhost:5000/app:latest").image_tag
        == "localhost:5000/app:latest"
    )

    for bad in ("--output=/tmp/canary", "-c", " --output=/tmp/canary", "", "   "):
        with pytest.raises(ValidationError):
            AuditSecurityInput(image_tag=bad)
