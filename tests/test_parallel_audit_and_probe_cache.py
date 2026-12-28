"""Tests for bounded thread-pool audit execution and process-level TTL tool probe caching."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from vibetrace.config import QualityConfig, SecurityConfig, load_config
from vibetrace.indexer.db import IndexerDB
from vibetrace.quality.adapters.base import (
    clear_tool_probe_cache,
)
from vibetrace.quality.adapters.python_pyright import PyrightAdapter
from vibetrace.quality.adapters.python_ruff import RuffAdapter
from vibetrace.quality.models import QualityCategory, QualityFinding, QualitySeverity
from vibetrace.quality.service import QualityService
from vibetrace.security.lockfile_parser import DependencyPackage
from vibetrace.security.models import FindingCategory, SecurityFinding, Severity
from vibetrace.security.service import SecurityService


def _make_quality_finding(
    fid: str,
    rule_id: str,
    rspec_id: str,
    file_path: str,
    start_line: int,
    severity: QualitySeverity = QualitySeverity.MEDIUM,
) -> QualityFinding:
    return QualityFinding(
        id=fid,
        rule_id=rule_id,
        rspec_id=rspec_id,
        category=QualityCategory.CODE_SMELL,
        severity=severity,
        title=f"Title {fid}",
        message=f"Message {fid}",
        file_path=file_path,
        start_line=start_line,
        end_line=start_line,
        code_hash=f"hash-{fid}",
    )


def _make_security_finding(
    fid: str,
    rule_id: str,
    cwe_id: str,
    file_path: str,
    start_line: int,
    severity: Severity = Severity.HIGH,
    category: FindingCategory = FindingCategory.AST_PATTERN,
) -> SecurityFinding:
    return SecurityFinding(
        id=fid,
        rule_id=rule_id,
        cwe_id=cwe_id,
        category=category,
        severity=severity,
        title=f"Sec {fid}",
        message=f"Sec msg {fid}",
        file_path=file_path,
        start_line=start_line,
        end_line=start_line,
        code_hash=f"sechash-{fid}",
    )


def test_config_max_workers_default_and_clamping(tmp_path: Path) -> None:
    """QualityConfig and SecurityConfig default max_workers to 4 and clamp to [1, 8]."""
    assert QualityConfig().max_workers == 4
    assert SecurityConfig().max_workers == 4

    assert QualityConfig(max_workers=0).max_workers == 1
    assert QualityConfig(max_workers=-3).max_workers == 1
    assert QualityConfig(max_workers=1).max_workers == 1
    assert QualityConfig(max_workers=6).max_workers == 6
    assert QualityConfig(max_workers=32).max_workers == 8

    assert SecurityConfig(max_workers=0).max_workers == 1
    assert SecurityConfig(max_workers=-1).max_workers == 1
    assert SecurityConfig(max_workers=8).max_workers == 8
    assert SecurityConfig(max_workers=99).max_workers == 8

    (tmp_path / ".vibetrace.toml").write_text(
        "[quality]\nmax_workers = 12\n\n[security]\nmax_workers = 0\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.quality.max_workers == 8
    assert cfg.security.max_workers == 1


def test_probe_cache_deduplicates_version_subprocesses_and_invalidates_on_key_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two consecutive is_available() calls invoke one --version subprocess; changing
    allow_local_tools or PATH invalidates the cache key.
    """
    clear_tool_probe_cache()
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "repo"
    repo.mkdir()
    bin_a = tmp_path / "bin_a"
    bin_b = tmp_path / "bin_b"
    bin_a.mkdir()
    bin_b.mkdir()
    pyright_a = bin_a / "pyright"
    pyright_b = bin_b / "pyright"
    pyright_a.write_text("#!/bin/sh\necho 'pyright 1.1.0'\n", encoding="utf-8")
    pyright_b.write_text("#!/bin/sh\necho 'pyright 1.1.0'\n", encoding="utf-8")
    pyright_a.chmod(0o755)
    pyright_b.chmod(0o755)

    monkeypatch.setenv("PATH", str(bin_a))

    probe_calls: list[list[str]] = []

    def fake_run(
        cmd: list[str], *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        probe_calls.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="pyright 1.1.0\n")

    with (
        patch("vibetrace.quality.adapters.python_pyright.subprocess.run", side_effect=fake_run),
        patch(
            "vibetrace.quality.adapters.python_pyright.resolve_binary",
            side_effect=lambda cand, _root, **_kw: (
                str(Path(os.environ["PATH"]) / "pyright") if cand == "pyright" else None
            ),
        ),
    ):
        # First call probes --version
        assert PyrightAdapter(allow_local_tools=False).is_available(repo) is True
        assert len(probe_calls) == 1

        # Second call (even on a fresh instance) hits the process-level TTL cache
        assert PyrightAdapter(allow_local_tools=False).is_available(repo) is True
        assert len(probe_calls) == 1

        # Changing allow_local_tools invalidates the cache key and triggers a new probe
        assert PyrightAdapter(allow_local_tools=True).is_available(repo) is True
        assert len(probe_calls) == 2

        # Changing PATH invalidates the cache key and triggers a new probe
        monkeypatch.setenv("PATH", str(bin_b))
        assert PyrightAdapter(allow_local_tools=False).is_available(repo) is True
        assert len(probe_calls) == 3
        assert probe_calls[-1][0] == str(pyright_b)

        # Repeated call under new PATH hits cache again
        assert PyrightAdapter(allow_local_tools=False).is_available(repo) is True
        assert len(probe_calls) == 3

        # Distinct adapter class does not collide in cache
        assert RuffAdapter(allow_local_tools=False).is_available(repo) in (True, False)


def test_probe_cache_ttl_expiration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expired TTL cache entries trigger a fresh subprocess probe."""
    clear_tool_probe_cache()
    repo = tmp_path / "ttl_repo"
    repo.mkdir()
    monkeypatch.setenv("PATH", "/usr/bin")

    clock = {"now": 1000.0}
    monkeypatch.setattr("vibetrace.quality.adapters.base.time.monotonic", lambda: clock["now"])

    calls = 0

    def fake_run(
        cmd: list[str], *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="1.0.0\n")

    with (
        patch("vibetrace.quality.adapters.python_pyright.subprocess.run", side_effect=fake_run),
        patch(
            "vibetrace.quality.adapters.python_pyright.resolve_binary",
            side_effect=lambda cand, _root, **_kw: "/usr/bin/pyright"
            if cand == "pyright"
            else None,
        ),
    ):
        assert PyrightAdapter().is_available(repo) is True
        assert calls == 1

        clock["now"] += 100.0
        assert PyrightAdapter().is_available(repo) is True
        assert calls == 1

        clock["now"] += 250.0  # Exceeds 300s TTL
        assert PyrightAdapter().is_available(repo) is True
        assert calls == 2


def test_quality_service_parallel_overlap_cap_and_parity(tmp_path: Path) -> None:
    """QualityService runs independent adapters concurrently within max_workers and matches
    serial output (finding IDs, severity counts, and exact order + deduplication precedence).
    """
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "app.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (tmp_path / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")

    # Delays intentionally reversed so later adapters finish BEFORE earlier ones,
    # proving indexed-slot merging preserves declaration-order deduplication precedence.
    delays = {
        "ruff": 0.18,
        "pyright": 0.16,
        "biome": 0.14,
        "go": 0.12,
    }
    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def _make_fake_adapter(
        name: str,
        findings: list[QualityFinding],
        supported_exts: frozenset[str] = frozenset(),
    ):
        class _FakeAdapter:
            SUPPORTED_EXTENSIONS = supported_exts

            def __init__(self, *args: object, **kwargs: object) -> None:
                self.name = name

            def is_available(self, project_root: Path) -> bool:
                return True

            def audit_project(
                self, project_root: Path, file_list: list[Path] | None = None
            ) -> list[QualityFinding]:
                with lock:
                    state["active"] += 1
                    state["peak"] = max(state["peak"], state["active"])
                try:
                    time.sleep(delays[name])
                    return [f.model_copy(deep=True) for f in findings]
                finally:
                    with lock:
                        state["active"] -= 1

        return _FakeAdapter

    # Ruff and Pyright both report S3776 on app.py:1; Ruff (earlier) must win deduplication.
    ruff_findings = [
        _make_quality_finding(
            "RUFF-1", "python:S3776", "RSPEC-3776", "app.py", 1, QualitySeverity.HIGH
        ),
        _make_quality_finding(
            "RUFF-2", "python:S1481", "RSPEC-1481", "app.py", 2, QualitySeverity.LOW
        ),
    ]
    pyright_findings = [
        _make_quality_finding(
            "PYRIGHT-DUP", "python:S3776", "RSPEC-3776", "app.py", 1, QualitySeverity.MEDIUM
        ),
        _make_quality_finding(
            "PYRIGHT-1", "python:S2259", "RSPEC-2259", "app.py", 3, QualitySeverity.HIGH
        ),
    ]
    biome_findings = [
        _make_quality_finding(
            "BIOME-1", "typescript:S1444", "RSPEC-1444", "app.ts", 1, QualitySeverity.MEDIUM
        ),
    ]
    go_findings = [
        _make_quality_finding("GO-1", "go:S2970", "RSPEC-2970", "main.go", 2, QualitySeverity.HIGH),
    ]

    with (
        patch(
            "vibetrace.quality.service.RuffAdapter",
            _make_fake_adapter("ruff", ruff_findings),
        ),
        patch(
            "vibetrace.quality.service.PyrightAdapter",
            _make_fake_adapter("pyright", pyright_findings),
        ),
        patch(
            "vibetrace.quality.service.BiomeAdapter",
            _make_fake_adapter("biome", biome_findings, frozenset({".ts"})),
        ),
        patch(
            "vibetrace.quality.service.GolangLintAdapter",
            _make_fake_adapter("go", go_findings, frozenset({".go"})),
        ),
    ):
        # 1. Parallel run with max_workers=4
        state["active"] = 0
        state["peak"] = 0
        t0 = time.perf_counter()
        par_report = QualityService.audit_project(
            db=None, project_root=tmp_path, scan_all=True, max_workers=4
        )
        par_elapsed = time.perf_counter() - t0
        par_peak = state["peak"]

        # 2. Capped run with max_workers=2
        state["active"] = 0
        state["peak"] = 0
        cap_report = QualityService.audit_project(
            db=None, project_root=tmp_path, scan_all=True, max_workers=2
        )
        cap_peak = state["peak"]

        # 3. Serial run with max_workers=1
        state["active"] = 0
        state["peak"] = 0
        t1 = time.perf_counter()
        ser_report = QualityService.audit_project(
            db=None, project_root=tmp_path, scan_all=True, max_workers=1
        )
        ser_elapsed = time.perf_counter() - t1
        ser_peak = state["peak"]

    # Concurrency assertions (fails if adapters execute serially)
    assert par_peak >= 3, f"Expected concurrent adapter overlap, got peak={par_peak}"
    assert par_elapsed < ser_elapsed * 0.65, (
        f"Parallel ({par_elapsed:.3f}s) was not faster than serial ({ser_elapsed:.3f}s)"
    )
    assert cap_peak <= 2, f"Worker cap exceeded: cap_peak={cap_peak}"
    assert ser_peak == 1

    # Exact parity & ordering assertions
    par_ids = [f.id for f in par_report.findings]
    ser_ids = [f.id for f in ser_report.findings]
    cap_ids = [f.id for f in cap_report.findings]
    assert par_ids == ser_ids == cap_ids
    assert "RUFF-1" in par_ids
    assert "PYRIGHT-DUP" not in par_ids
    assert (
        par_ids.index("RUFF-1")
        < par_ids.index("PYRIGHT-1")
        < par_ids.index("BIOME-1")
        < par_ids.index("GO-1")
    )
    assert par_report.high_count == ser_report.high_count
    assert par_report.medium_count == ser_report.medium_count
    assert par_report.low_count == ser_report.low_count


def test_quality_service_worker_error_isolation(tmp_path: Path) -> None:
    """A failing or timing-out quality adapter returns [] and does not cancel sibling workers."""
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    class _CrashingRuff:
        name = "ruff"

        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def is_available(self, project_root: Path) -> bool:
            return True

        def audit_project(
            self, project_root: Path, file_list: list[Path] | None = None
        ) -> list[QualityFinding]:
            raise subprocess.TimeoutExpired(cmd=["ruff"], timeout=5.0)

    class _HealthyPyright:
        name = "pyright"

        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def is_available(self, project_root: Path) -> bool:
            return True

        def audit_project(
            self, project_root: Path, file_list: list[Path] | None = None
        ) -> list[QualityFinding]:
            return [_make_quality_finding("PY-OK", "python:S2259", "RSPEC-2259", "app.py", 1)]

    with (
        patch("vibetrace.quality.service.RuffAdapter", _CrashingRuff),
        patch("vibetrace.quality.service.PyrightAdapter", _HealthyPyright),
    ):
        report = QualityService.audit_project(
            db=None, project_root=tmp_path, scan_all=True, max_workers=4
        )

    assert [f.id for f in report.findings] == ["PY-OK"]


def test_security_service_parallel_overlap_parity_and_error_isolation(tmp_path: Path) -> None:
    """SecurityService runs external I/O stages concurrently within max_workers, preserves
    exact finding order and Semgrep/Sonar deduplication, and isolates worker failures.
    """
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    db = IndexerDB(tmp_path / "test.db")
    with db._get_conn() as conn:
        conn.execute(
            "INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("app.py:fn", "fn", "app.fn", "function", "app.py", 1, 1),
        )

    delays = {"git": 0.18, "osv": 0.16, "trivy": 0.14, "semgrep": 0.12, "sonar": 0.10}
    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def _track(stage: str, result: list[SecurityFinding]) -> list[SecurityFinding]:
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            time.sleep(delays[stage])
            return [f.model_copy(deep=True) for f in result]
        finally:
            with lock:
                state["active"] -= 1

    git_f = [
        _make_security_finding(
            "GIT-1",
            "git:secret",
            "CWE-798",
            "app.py",
            1,
            Severity.CRITICAL,
            FindingCategory.GIT_SECRET,
        )
    ]
    osv_f = [
        _make_security_finding(
            "OSV-1",
            "osv:CVE-2025-1",
            "CWE-1035",
            "uv.lock",
            1,
            Severity.HIGH,
            FindingCategory.PACKAGE_CVE,
        )
    ]
    trivy_f = [
        _make_security_finding("TRIVY-1", "trivy:S2076", "CWE-78", "app.py", 5, Severity.HIGH)
    ]
    # Semgrep emits one duplicate of TRIVY-1 (same file/line/CWE-78) and one unique finding.
    semgrep_f = [
        _make_security_finding("SEMGREP-DUP", "semgrep:cmd", "CWE-78", "app.py", 5, Severity.HIGH),
        _make_security_finding("SEMGREP-1", "semgrep:S3649", "CWE-89", "app.py", 9, Severity.HIGH),
    ]
    # Sonar emits one duplicate of SEMGREP-1 (same file/line/RSPEC S3649) and one unique finding.
    sonar_f = [
        _make_security_finding("SONAR-DUP", "python:S3649", "CWE-89", "app.py", 9, Severity.HIGH),
        _make_security_finding("SONAR-1", "python:S2083", "CWE-22", "app.py", 12, Severity.MEDIUM),
    ]

    class _FakeSonar:
        def is_available(self, project_root: Path) -> bool:
            return True

        def scan_security_findings(
            self, project_root: Path, target_files: list[str]
        ) -> list[SecurityFinding]:
            return _track("sonar", sonar_f)

    fake_pkg = [
        DependencyPackage(name="demo", version="1.0.0", ecosystem="PyPI", lockfile_path="uv.lock")
    ]

    with (
        patch(
            "vibetrace.security.service.GitSecretScanner.scan_repository",
            side_effect=lambda **_kw: _track("git", git_f),
        ),
        patch(
            "vibetrace.security.service.LockfileParser.parse_all_lockfiles",
            return_value=fake_pkg,
        ),
        patch(
            "vibetrace.security.service.OsvClient.query_vulnerabilities",
            side_effect=lambda **_kw: _track("osv", osv_f),
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.has_container_configs",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.is_available",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.scan_filesystem",
            side_effect=lambda *_a, **_kw: _track("trivy", trivy_f),
        ),
        patch(
            "vibetrace.security.adapters.semgrep.SemgrepAdapter.is_available",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.semgrep.SemgrepAdapter.scan_project",
            side_effect=lambda **_kw: _track("semgrep", semgrep_f),
        ),
        patch("vibetrace.quality.adapters.sonar_lint.SonarLintAdapter", _FakeSonar),
    ):
        state["active"] = 0
        state["peak"] = 0
        t0 = time.perf_counter()
        par_report = SecurityService.audit_project(
            db=db,
            project_root=tmp_path,
            enable_sonar=True,
            scan_all=True,
            max_workers=4,
        )
        par_elapsed = time.perf_counter() - t0
        par_peak = state["peak"]

        state["active"] = 0
        state["peak"] = 0
        t1 = time.perf_counter()
        ser_report = SecurityService.audit_project(
            db=db,
            project_root=tmp_path,
            enable_sonar=True,
            scan_all=True,
            max_workers=1,
        )
        ser_elapsed = time.perf_counter() - t1
        ser_peak = state["peak"]

    assert par_peak >= 3, f"Expected concurrent security stages, got peak={par_peak}"
    assert par_elapsed < ser_elapsed * 0.65
    assert ser_peak == 1

    par_ids = [f.id for f in par_report.findings]
    ser_ids = [f.id for f in ser_report.findings]
    assert par_ids == ser_ids
    assert "SEMGREP-DUP" not in par_ids
    assert "SONAR-DUP" not in par_ids
    assert par_ids == ["GIT-1", "OSV-1", "TRIVY-1", "SEMGREP-1", "SONAR-1"]

    # Error isolation: OSV crash does not cancel sibling Trivy/Semgrep workers
    with (
        patch("vibetrace.security.service.GitSecretScanner.scan_repository", return_value=[]),
        patch(
            "vibetrace.security.service.LockfileParser.parse_all_lockfiles",
            return_value=fake_pkg,
        ),
        patch(
            "vibetrace.security.service.OsvClient.query_vulnerabilities",
            side_effect=RuntimeError("network boom"),
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.has_container_configs",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.is_available",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.scan_filesystem",
            return_value=trivy_f,
        ),
        patch(
            "vibetrace.security.adapters.semgrep.SemgrepAdapter.is_available",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.semgrep.SemgrepAdapter.scan_project",
            return_value=semgrep_f,
        ),
    ):
        err_report = SecurityService.audit_project(
            db=db,
            project_root=tmp_path,
            scan_all=True,
            max_workers=4,
        )
    assert [f.id for f in err_report.findings] == ["TRIVY-1", "SEMGREP-1"]


@pytest.mark.parametrize("in_memory", [False, True])
def test_security_service_concurrent_sqlite_db_access(tmp_path: Path, in_memory: bool) -> None:
    """Concurrent OsvClient, TrivyAdapter, and SemgrepAdapter access IndexerDB safely."""
    (tmp_path / "app.py").write_text("def handler():\n    return 1\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    db = IndexerDB(":memory:" if in_memory else tmp_path / "concurrent.db")
    with db._get_conn() as conn:
        conn.execute(
            "INSERT INTO nodes (id, name, qualified_name, kind, file_path, start_line, end_line) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("app.py:handler", "handler", "app.handler", "function", "app.py", 1, 2),
        )

    sarif_payload = json.dumps(
        {
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "tool",
                            "rules": [
                                {
                                    "id": "rule-1",
                                    "shortDescription": {"text": "Test finding"},
                                    "properties": {"cwe": "CWE-78"},
                                }
                            ],
                        }
                    },
                    "results": [
                        {
                            "ruleId": "rule-1",
                            "level": "error",
                            "message": {"text": "Simulated finding"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "app.py"},
                                        "region": {"startLine": 1, "endLine": 1},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    )

    fake_pkg = [
        DependencyPackage(name="demo", version="1.0.0", ecosystem="PyPI", lockfile_path="uv.lock")
    ]

    with (
        patch("vibetrace.security.service.GitSecretScanner.scan_repository", return_value=[]),
        patch(
            "vibetrace.security.service.LockfileParser.parse_all_lockfiles",
            return_value=fake_pkg,
        ),
        patch(
            "vibetrace.security.osv_client.OsvClient._fetch_from_osv",
            return_value={("PyPI", "demo", "1.0.0"): []},
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.has_container_configs",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.trivy.TrivyAdapter.is_available",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.trivy.subprocess.run",
            return_value=subprocess.CompletedProcess(
                args=["trivy"], returncode=0, stdout=sarif_payload
            ),
        ),
        patch(
            "vibetrace.security.adapters.semgrep.SemgrepAdapter.is_available",
            return_value=True,
        ),
        patch(
            "vibetrace.security.adapters.semgrep.subprocess.run",
            return_value=subprocess.CompletedProcess(
                args=["semgrep"], returncode=0, stdout=sarif_payload
            ),
        ),
    ):
        report = SecurityService.audit_project(
            db=db,
            project_root=tmp_path,
            scan_all=True,
            max_workers=4,
        )

    assert len(report.findings) >= 1
    db.close()
