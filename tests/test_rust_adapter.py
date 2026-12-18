"""Unit tests for Rust Cargo Clippy adapter and Sonar RSPEC translation."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import pytest

from vibetrace.cli_config import cmd_config_quality
from vibetrace.config import trust_repo_path, untrust_repo_path
from vibetrace.quality.adapters.rust_clippy import CargoClippyAdapter
from vibetrace.quality.models import QualityCategory, QualitySeverity
from vibetrace.quality.service import QualityService


def test_rust_adapter_message_mapping(tmp_path: Path) -> None:
    """Verifies mapping of raw cargo clippy compiler messages to Sonar RSPEC findings."""
    adapter = CargoClippyAdapter()

    # 1. Cognitive complexity message
    cog_msg = {
        "code": {"code": "clippy::cognitive_complexity"},
        "message": "the function has a cognitive complexity of (18/15)",
        "spans": [
            {
                "file_name": "src/algo.rs",
                "line_start": 42,
                "line_end": 75,
                "is_primary": True,
            }
        ],
        "rendered": (
            "warning: the function has a cognitive complexity of (18/15)\n"
            "  --> src/algo.rs:42:1\n"
            "   |\n"
            "42 | fn process() {\n"
        ),
    }

    f1 = adapter._map_compiler_message(cog_msg, tmp_path)
    assert f1 is not None
    assert f1.rspec_id == "RSPEC-3776"
    assert f1.category == QualityCategory.COMPLEXITY
    assert f1.file_path == "src/algo.rs"
    assert f1.start_line == 42

    # 2. Reliability / unwrap_used message
    unwrap_msg = {
        "code": {"code": "clippy::unwrap_used"},
        "message": "used `unwrap()` on an `Option` value",
        "spans": [
            {
                "file_name": "src/main.rs",
                "line_start": 10,
                "line_end": 10,
                "is_primary": True,
            }
        ],
    }

    f2 = adapter._map_compiler_message(unwrap_msg, tmp_path)
    assert f2 is not None
    assert f2.rspec_id == "RSPEC-2970"
    assert f2.category == QualityCategory.RELIABILITY
    assert f2.severity == QualitySeverity.HIGH


def test_rust_adapter_audit_project_filtering(tmp_path: Path, monkeypatch) -> None:
    """Verifies audit_project filters messages by target file list."""
    adapter = CargoClippyAdapter()

    messages = [
        {
            "code": {"code": "clippy::collapsible_if"},
            "message": "this `if` statement can be collapsed",
            "spans": [
                {"file_name": "src/lib.rs", "line_start": 5, "line_end": 8, "is_primary": True}
            ],
        },
        {
            "code": {"code": "clippy::needless_return"},
            "message": "unneeded `return` statement",
            "spans": [
                {"file_name": "src/other.rs", "line_start": 20, "line_end": 20, "is_primary": True}
            ],
        },
    ]

    monkeypatch.setattr(adapter, "_run_clippy", lambda root: messages)

    # Filter to only src/lib.rs
    findings = adapter.audit_project(tmp_path, [tmp_path / "src" / "lib.rs"])
    assert len(findings) == 1
    assert findings[0].file_path == "src/lib.rs"
    assert findings[0].rspec_id == "RSPEC-1066"


def test_rust_adapter_availability_detection(tmp_path: Path) -> None:
    """Verifies is_available returns False when no Cargo.toml exists, and True when created."""
    adapter = CargoClippyAdapter()
    assert adapter.is_available(tmp_path) is False

    cargo_file = tmp_path / "Cargo.toml"
    cargo_file.write_text("[package]\nname = 'test'\nversion = '0.1.0'\n", encoding="utf-8")

    # If cargo is installed on system, availability becomes True
    if adapter._find_runner(tmp_path):
        assert adapter.is_available(tmp_path) is True


def _create_rust_crate_with_build_rs(repo: Path, marker: Path) -> None:
    """Creates a minimal offline Rust crate whose build.rs writes a marker file."""
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "Cargo.toml").write_text(
        '[package]\nname = "untrusted_demo"\nversion = "0.1.0"\nedition = "2021"\n',
        encoding="utf-8",
    )
    (repo / "src" / "lib.rs").write_text(
        "pub fn greet() -> i32 {\n    let unused_val = 1;\n    42\n}\n",
        encoding="utf-8",
    )
    marker_escaped = str(marker).replace("\\", "\\\\")
    (repo / "build.rs").write_text(
        f'fn main() {{ std::fs::write("{marker_escaped}", "build_rs_executed").unwrap(); }}\n',
        encoding="utf-8",
    )


def test_rust_adapter_blocks_untrusted_repo_and_allows_trusted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verifies CargoClippyAdapter and QualityService require repo trust before running cargo."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    monkeypatch.setenv("CARGO_NET_OFFLINE", "true")

    repo = tmp_path / "untrusted_rust_repo"
    marker = tmp_path / "build_rs_canary.txt"
    _create_rust_crate_with_build_rs(repo, marker)

    untrusted_adapter = CargoClippyAdapter(allow_local_tools=False)
    assert untrusted_adapter._find_runner(repo) is None
    assert untrusted_adapter.is_available(repo) is False
    assert untrusted_adapter._run_clippy(repo) == []
    assert untrusted_adapter.audit_project(repo) == []
    fix_res = untrusted_adapter.fix_files(repo)
    assert fix_res["available"] is False
    assert fix_res["success"] is False
    assert not marker.exists()

    # QualityService.audit_project and fix_project must not invoke cargo clippy on untrusted repos
    QualityService.audit_project(
        db=None,
        project_root=repo,
        scan_all=True,
        allow_local_tools=False,
    )
    fix_service_res = QualityService.fix_project(project_root=repo, allow_local_tools=False)
    assert "rust" not in fix_service_res["engines"]
    assert not marker.exists()

    # cli_config.cmd_config_quality should report Rust config cleanly without running cargo clippy
    rc = cmd_config_quality(argparse.Namespace(path=str(repo), set_opt=None))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "Rust (cargo clippy)" in captured
    assert "Cargo.toml" in captured
    assert not marker.exists()

    if not shutil.which("cargo"):
        return

    # 1. Explicit opt-in via allow_local_tools=True allows cargo clippy execution
    explicit_adapter = CargoClippyAdapter(allow_local_tools=True)
    assert explicit_adapter._find_runner(repo) is not None
    assert explicit_adapter.is_available(repo) is True
    explicit_findings = explicit_adapter.audit_project(repo)
    assert marker.exists()
    assert any(f.rspec_id == "RSPEC-1481" for f in explicit_findings)

    # 2. User-owned ~/.vibetrace/trusted_repos.json allows cargo clippy with allow_local_tools=False
    marker.unlink()
    shutil.rmtree(repo / "target", ignore_errors=True)
    trust_repo_path(repo)
    try:
        stored_trust_adapter = CargoClippyAdapter(allow_local_tools=False)
        assert stored_trust_adapter._find_runner(repo) is not None
        assert stored_trust_adapter.is_available(repo) is True
        stored_findings = stored_trust_adapter.audit_project(repo)
        assert marker.exists()
        assert any(f.rspec_id == "RSPEC-1481" for f in stored_findings)
    finally:
        assert untrust_repo_path(repo) is True

    # 3. After untrusting, even a previously-used adapter instance with cached runner must block
    marker.unlink()
    shutil.rmtree(repo / "target", ignore_errors=True)
    assert stored_trust_adapter._find_runner(repo) is None
    assert stored_trust_adapter.is_available(repo) is False
    assert stored_trust_adapter._run_clippy(repo) == []
    assert stored_trust_adapter.fix_files(repo)["available"] is False
    assert not marker.exists()
