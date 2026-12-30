"""Unit and integration tests for VibeTrace Code Quality & Maintainability Module."""

from __future__ import annotations

import tempfile
from pathlib import Path

from vibetrace.quality.baseline import QualityBaselineManager
from vibetrace.quality.complexity import analyze_python_complexities
from vibetrace.quality.formatters import format_quality_audit_md, format_quality_audit_sarif
from vibetrace.quality.models import QualityCategory, QualitySeverity
from vibetrace.quality.service import QualityService
from vibetrace.quality.smells import analyze_python_smells


def test_cognitive_complexity_simple() -> None:
    code = """
def simple_add(a, b):
    return a + b
"""
    comps, findings = analyze_python_complexities("test.py", code, threshold=15)
    assert len(comps) == 1
    assert comps[0].cognitive_complexity == 0
    assert len(findings) == 0


def test_cognitive_complexity_nested_increments() -> None:
    code = """
def complex_fn(items):
    total = 0
    for a in items:              # +1
        if a > 0:                # +2 (nested in for)
            for b in range(a):   # +3 (nested in if in for)
                if b % 2 == 0:   # +4 (nested 3 deep)
                    total += b
    return total
"""
    comps, findings = analyze_python_complexities("test.py", code, threshold=5)
    assert len(comps) == 1
    # 1 (for) + 2 (if) + 3 (for) + 4 (if) = 10
    assert comps[0].cognitive_complexity == 10
    assert len(findings) == 1
    assert findings[0].rule_id == "python:S3776"
    assert findings[0].severity == QualitySeverity.HIGH
    assert findings[0].category == QualityCategory.COMPLEXITY


def test_smell_mergeable_if_s1066() -> None:
    code = """
def check_file(file):
    if file.is_valid():
        if file.is_file():
            process(file)
"""
    findings = analyze_python_smells("test.py", code)
    s1066 = [f for f in findings if f.rule_id == "python:S1066"]
    assert len(s1066) == 1
    assert s1066[0].rule_id == "python:S1066"
    assert s1066[0].severity == QualitySeverity.MEDIUM
    assert "Merge this" in s1066[0].title


def test_smell_deep_nesting_s134() -> None:
    code = """
def deeply_nested():
    if True:
        for x in [1]:
            while True:
                try:
                    if False:
                        pass
                except Exception:
                    pass
                break
"""
    findings = analyze_python_smells("test.py", code)
    s134 = [f for f in findings if f.rule_id == "python:S134"]
    assert len(s134) >= 1
    assert s134[0].rule_id == "python:S134"


def test_smell_too_many_params_s107() -> None:
    code = """
def many_params(a, b, c, d, e, f, g, h):
    return a
"""
    findings = analyze_python_smells("test.py", code)
    s107 = [f for f in findings if f.rule_id == "python:S107"]
    assert len(s107) == 1
    assert s107[0].rule_id == "python:S107"
    assert s107[0].metric_value == 8.0


def test_smell_empty_function_s1186() -> None:
    code = """
def empty_no_doc():
    pass

def empty_with_doc():
    \"\"\"Allowed because it has documentation.\"\"\"
    pass
"""
    findings = analyze_python_smells("test.py", code)
    s1186 = [f for f in findings if f.rule_id == "python:S1186"]
    assert len(s1186) == 1
    assert s1186[0].symbol_name == "empty_no_doc"


def test_quality_baseline_and_hash_drift() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        finding_id = "QUAL-S1066-abc123"

        # Record approval
        QualityBaselineManager.record_exception(
            project_root=root,
            finding_id=finding_id,
            rule_id="python:S1066",
            file_path="src/app.py",
            code_hash="original_hash",
            rationale="Approved legacy structure",
            symbol_name="check_file",
        )

        # Baseline file created
        baseline_file = root / ".vibetrace" / "quality.toml"
        assert baseline_file.is_file()

        # Test finding matching hash -> APPROVED
        from vibetrace.quality.models import QualityFinding

        f1 = QualityFinding(
            id=finding_id,
            rule_id="python:S1066",
            rspec_id="RSPEC-1066",
            category=QualityCategory.CODE_SMELL,
            severity=QualitySeverity.MEDIUM,
            title="Merge this if",
            message="Mergeable if",
            file_path="src/app.py",
            code_hash="original_hash",
            symbol_name="check_file",
        )
        report = QualityBaselineManager.apply_baseline_to_findings([f1], root)
        assert report.approved_count == 1
        assert report.findings[0].status == "APPROVED"

        # Test finding with modified hash -> MODIFIED_CODE
        f2 = QualityFinding(
            id=finding_id,
            rule_id="python:S1066",
            rspec_id="RSPEC-1066",
            category=QualityCategory.CODE_SMELL,
            severity=QualitySeverity.MEDIUM,
            title="Merge this if",
            message="Mergeable if",
            file_path="src/app.py",
            code_hash="tampered_modified_hash",
            symbol_name="check_file",
        )
        report2 = QualityBaselineManager.apply_baseline_to_findings([f2], root)
        assert report2.modified_count == 1
        assert report2.findings[0].status == "MODIFIED_CODE"


def test_quality_service_and_formatters() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src_dir = root / "src"
        src_dir.mkdir(parents=True)
        py_file = src_dir / "sample.py"
        py_file.write_text(
            """
def complex_fn(a, b, c, d, e, f, g, h):
    if a:
        if b:
            return c
    return 0
""",
            encoding="utf-8",
        )

        report = QualityService.audit_project(
            db=None,
            project_root=root,
            complexity_threshold=1,
        )

        assert (
            report.total_findings >= 2
        )  # S107 (8 params) + S1066 (mergeable if) + S3776 (complexity > 1)
        md = format_quality_audit_md(report)
        assert "[QUALITY]" in md
        assert "Total Findings:" in md

        sarif = format_quality_audit_sarif(report)
        assert "VibeTrace-Quality" in sarif
        assert "sarif-2.1.0.json" in sarif


def test_exact_sonarqube_issue_reproduction() -> None:
    """Verifies that the exact SonarQube findings reported on cli_audit.py are caught."""
    original_snippet = """
def cmd_audit_security_legacy(args):
    is_strict = True
    fail_on = "HIGH"
    unapproved_medium = [1]
    has_failure = False

    if False:
        pass
    elif is_strict or fail_on in ("MEDIUM", "LOW"):
        if unapproved_medium:
            has_failure = True
    return has_failure
"""
    smell_findings = analyze_python_smells("cli_audit.py", original_snippet)
    s1066 = [f for f in smell_findings if f.rule_id == "python:S1066"]
    assert len(s1066) == 1
    assert s1066[0].rule_id == "python:S1066"
    assert "Merge this" in s1066[0].title


def test_inline_comment_suppression() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src = root / "src"
        src.mkdir()
        py_file = src / "suppressed.py"
        py_file.write_text(
            """
def check_stuff(file):
    # vibetrace:ignore[S1066]: Intentional condition separation # NOSONAR
    if file.is_valid():
        if file.is_file():
            return True
    return False
""",
            encoding="utf-8",
        )

        report = QualityService.audit_project(db=None, project_root=root)
        # Should be detected as finding, but status should be APPROVED (not UNAPPROVED)
        assert report.unapproved_count == 0
        assert report.approved_count == 1
        assert report.findings[0].tag == "inline-comment"


def test_baseline_triage_index_and_subsequent_skipping() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src = root / "src"
        src.mkdir()
        py_file = src / "auto.py"
        py_file.write_text(
            """
def check_stuff(file):
    if file.is_valid():
        if file.is_file():
            return True
    return False
""",
            encoding="utf-8",
        )

        # 1. Audit finds 1 unapproved finding
        report1 = QualityService.audit_project(db=None, project_root=root)
        assert report1.unapproved_count == 1
        finding = report1.findings[0]

        # 2. Triage & record into catalog (like audit splits and security)
        QualityService.record_exception(
            project_root=root,
            finding_id=finding.id,
            rule_id=finding.rule_id,
            file_path=finding.file_path,
            code_hash=finding.code_hash,
            rationale="Intentional fast path checked in review",
            tag="intentional",
            status="APPROVED",
        )

        # 3. Next audit run silently skips it because it matches the catalog
        report2 = QualityService.audit_project(db=None, project_root=root)
        assert report2.unapproved_count == 0
        assert report2.approved_count == 1
        assert report2.findings[0].status == "APPROVED"
        assert report2.findings[0].rationale == "Intentional fast path checked in review"
        assert report2.approved_count == 1


def test_mutable_default_s5714_and_b006_alias() -> None:
    code = """
def bad_fn(x, items=[]):
    items.append(x)
    return items

def good_fn(x, items=None):
    if items is None:
        items = []
    return items
"""
    findings = analyze_python_smells("test.py", code)
    s5714 = [f for f in findings if f.rule_id == "python:S5714"]
    assert len(s5714) == 1
    assert s5714[0].severity == QualitySeverity.HIGH
    assert s5714[0].category == QualityCategory.RELIABILITY


def test_self_comparison_s1764() -> None:
    code = """
def compare_things(x, y):
    if x == x:
        return 0
    return 1
"""
    findings = analyze_python_smells("test.py", code)
    s1764 = [f for f in findings if f.rule_id == "python:S1764"]
    assert len(s1764) == 1
    assert "Identical expressions" in s1764[0].title


def test_unreachable_code_s1763() -> None:
    code = """
def jumpy():
    return 42
    print("unreachable!")
"""
    findings = analyze_python_smells("test.py", code)
    s1763 = [f for f in findings if f.rule_id == "python:S1763"]
    assert len(s1763) == 1
    assert "terminal jump" in s1763[0].title


def test_duplicate_dict_key_s5712() -> None:
    code = """
config = {
    "host": "localhost",
    "port": 8080,
    "host": "0.0.0.0"
}
"""
    findings = analyze_python_smells("test.py", code)
    s5712 = [f for f in findings if f.rule_id == "python:S5712"]
    assert len(s5712) == 1
    assert "duplicate key 'host'" in s5712[0].title


def test_cross_ecosystem_alias_suppression() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src = root / "src"
        src.mkdir()
        py_file = src / "vendor_compat.py"
        py_file.write_text(
            """
# Test Flake8-Bugbear B006 alias suppressing Sonar S5714
# noqa: B006
def append_things(val, bag=[]):
    bag.append(val)
    return bag

# Test Flake8-Simplify SIM102 alias suppressing Sonar S1066
def nested(a, b):
    # noqa: SIM102
    if a:
        if b:
            return 1
    return 0
""",
            encoding="utf-8",
        )

        report = QualityService.audit_project(db=None, project_root=root)
        # Both should be suppressed via their vendor aliases!
        assert report.unapproved_count == 0
        assert report.approved_count == 2


def test_css_quality_analyzer_rules() -> None:
    from vibetrace.quality.css_analyzer import analyze_css_quality

    css_code = """
.input {
  color: white;
  background: rgba(255, 255, 255, 0.05);
  transition: all 0.2s ease;
}

.button {
  transition:
    transform 0.1s ease,
    opacity 0.2s ease;
}

.spinner {
  animation: spin 1s infinite;
}

@media (prefers-reduced-motion: no-preference) {
  .guarded-spinner {
    animation: spin 1s infinite;
  }
}

.override {
  background: red !important;
}
"""
    findings = analyze_css_quality("styles.css", css_code)
    rule_map = {f.rule_id: f for f in findings}

    assert "css:S7924" in rule_map  # Contrast
    assert "css:S9449" in rule_map  # Transition: all
    assert "css:S9440" in rule_map  # Reduced motion
    assert "css:S9423" in rule_map  # !important

    # Guarded spinner inside prefers-reduced-motion should not be flagged
    guarded = [f for f in findings if f.symbol_name == ".guarded-spinner"]
    assert len(guarded) == 0


def test_css_project_audit_integration() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src = root / "src"
        src.mkdir()
        css_file = src / "test.css"
        css_file.write_text(
            """
.box {
  width: 100px !important;
  transition: all 0.3s;
}
""",
            encoding="utf-8",
        )

        report = QualityService.audit_project(db=None, project_root=root)
        assert report.total_findings >= 2
        rule_ids = {f.rule_id for f in report.findings}
        assert "css:S9423" in rule_ids
        assert "css:S9449" in rule_ids


def test_typescript_file_audit_clean_handling(tmp_path: Path) -> None:
    from vibetrace.quality.service import QualityService

    ts_file = tmp_path / "test.tsx"
    ts_file.write_text("export const answer = 42;\n", encoding="utf-8")

    report = QualityService.audit_project(
        db=None,
        project_root=tmp_path,
        file_list=[str(ts_file)],
    )
    assert report.total_findings == 0


def test_dockerfile_quality_analyzer() -> None:
    from vibetrace.quality.docker_analyzer import analyze_docker_quality

    dockerfile_code = """
FROM python:3.12-slim

# docker:S6506: relative workdir
WORKDIR app

# docker:S6505: ADD used for local files
ADD ./src /app/src

# docker:S6504: duplicate CMD in same stage
CMD ["python", "server.py"]
CMD ["python", "main.py"]

# Valid remote ADD (should NOT be flagged)
ADD https://example.com/archive.tar.gz /tmp/archive.tar.gz
"""
    findings = analyze_docker_quality("Dockerfile", dockerfile_code)
    rule_ids = {f.rule_id for f in findings}

    assert "docker:S6506" in rule_ids  # relative workdir
    assert "docker:S6505" in rule_ids  # ADD local file
    assert "docker:S6504" in rule_ids  # duplicate CMD

    # Remote ADD should not be flagged as S6505
    s6505_findings = [f for f in findings if f.rule_id == "docker:S6505"]
    assert len(s6505_findings) == 1  # only local ADD


def test_s3358_nested_ternary_detector() -> None:
    from vibetrace.quality.smells import analyze_python_smells

    code = """
def format_icon(cg):
    icon = "✅" if cg.ok else ("❌" if cg.enforced else "⚠️")
    simple = "yes" if cg.ok else "no"
    return icon, simple
"""
    findings = analyze_python_smells("test.py", code)
    s3358_findings = [f for f in findings if f.rule_id == "python:S3358"]
    assert len(s3358_findings) == 1
    assert s3358_findings[0].rspec_id == "RSPEC-3358"
    assert s3358_findings[0].start_line == 3


def test_cwe_taxonomy_manager_and_enrichment() -> None:
    from vibetrace.quality.models import QualityCategory, QualityFinding, QualitySeverity
    from vibetrace.taxonomy import CweTaxonomyManager, normalize_cwe_id

    # Normalization tests
    assert normalize_cwe_id("89") == "CWE-89"
    assert normalize_cwe_id("cwe_89") == "CWE-89"
    assert normalize_cwe_id("CWE-89") == "CWE-89"

    # Taxonomy entry lookups
    cwe89 = CweTaxonomyManager.get_cwe("CWE-89")
    assert cwe89 is not None
    assert "SQL" in cwe89["name"]
    assert cwe89["owasp"] == "A03:2021-Injection"
    assert CweTaxonomyManager.get_owasp_short("CWE-89") == "A03:2021"
    assert CweTaxonomyManager.get_badge("CWE-89") == "[CWE-89 | OWASP A03:2021]"

    # Non-OWASP CWE
    assert CweTaxonomyManager.get_badge("CWE-481") == "[CWE-481]"

    # Finding enrichment
    f = QualityFinding(
        id="QUAL-TEST-1",
        rule_id="python:S481",
        rspec_id="RSPEC-481",
        cwe_id="481",
        category=QualityCategory.RELIABILITY,
        severity=QualitySeverity.HIGH,
        title="Assigning instead of comparing in Python",
        message="Assignment operator used inside conditional",
        file_path="src/main.py",
        code_hash="abcdef123456",
    )
    CweTaxonomyManager.enrich_finding(f)
    assert f.cwe_id == "CWE-481"
    assert "CWE-481" in f.cwe_ids


def test_declarative_quality_rules_semgrep() -> None:
    from vibetrace.quality.declarative_rules import (
        BUILTIN_DECLARATIVE_QUALITY_RULES,
        DeclarativeQualityRuleManager,
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        py_file = root / "app.py"
        py_file.write_text(
            "class Foo:\n    def __init__(self):\n        return 123\n",
            encoding="utf-8",
        )

        findings = DeclarativeQualityRuleManager.scan_file_with_rules(
            "app.py", root, BUILTIN_DECLARATIVE_QUALITY_RULES
        )
        assert len(findings) >= 1
        s112 = [f for f in findings if f.rspec_id == "RSPEC-112"]
        assert len(s112) == 1
        assert s112[0].cwe_id == "CWE-398"
        assert "TypeError" in s112[0].message


def test_ruff_alias_bridge_resolution() -> None:
    from vibetrace.quality.rules import get_rule_spec, resolve_canonical_rule_id

    # Known mapped alias for native rules
    assert resolve_canonical_rule_id("SIM102") == "S1066"
    assert resolve_canonical_rule_id("B006") == "S5714"
    assert resolve_canonical_rule_id("PLR0912") == "S134"
    spec = get_rule_spec("S1066")
    assert spec is not None
    assert spec.rspec_id == "RSPEC-1066"


def _init_git_repo(root: Path) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=root, check=True)


def test_quality_audit_git_changed_default_vs_all_and_non_git(tmp_path: Path) -> None:
    """Verify quality audit defaults to changed Git files, supports --all, and handles non-Git."""
    import subprocess

    from vibetrace.quality.service import QualityService

    # 1. Non-Git directory falls back cleanly to whole-repo scan
    non_git = tmp_path / "non_git"
    (non_git / "src").mkdir(parents=True)
    (non_git / "src" / "bad.py").write_text(
        "def f(a, b, c, d, e, f, g, h, i):\n    pass\n",
        encoding="utf-8",
    )
    rep_non_git = QualityService.audit_project(db=None, project_root=non_git)
    assert rep_non_git.scope_mode == "all"
    assert rep_non_git.scope_note is not None
    assert "Not a Git repository" in rep_non_git.scope_note
    assert rep_non_git.total_findings >= 1

    # 2. Git repository: clean tree -> fast 0 findings + --all hint
    git_repo = tmp_path / "git_repo"
    (git_repo / "src").mkdir(parents=True)
    committed = git_repo / "src" / "committed_bad.py"
    committed.write_text(
        "def old_bad(a, b, c, d, e, f, g, h, i):\n    pass\n",
        encoding="utf-8",
    )
    _init_git_repo(git_repo)
    subprocess.run(["git", "add", "."], cwd=git_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=git_repo, check=True)

    rep_clean = QualityService.audit_project(db=None, project_root=git_repo)
    assert rep_clean.scope_mode == "changed"
    assert rep_clean.total_findings == 0
    assert rep_clean.scope_note is not None
    assert "--all" in rep_clean.scope_note

    # 3. Adding an untracked file scans ONLY the untracked file (not committed_bad.py)
    untracked = git_repo / "src" / "new_bad.py"
    untracked.write_text(
        "def fresh_bad(a, b, c, d, e, f, g, h, i):\n    pass\n",
        encoding="utf-8",
    )
    rep_dirty = QualityService.audit_project(db=None, project_root=git_repo)
    assert rep_dirty.scope_mode == "changed"
    dirty_files = {f.file_path for f in rep_dirty.findings}
    assert "src/new_bad.py" in dirty_files
    assert "src/committed_bad.py" not in dirty_files

    # 4. scan_all=True (--all) scans the whole repository including committed_bad.py
    rep_all = QualityService.audit_project(db=None, project_root=git_repo, scan_all=True)
    assert rep_all.scope_mode == "all"
    all_files = {f.file_path for f in rep_all.findings}
    assert {"src/committed_bad.py", "src/new_bad.py"}.issubset(all_files)

    # 5. CLI parser exposes --all and removes --sonar-all
    import pytest

    from vibetrace.cli import build_parser

    parser = build_parser()
    q_args = parser.parse_args(["audit", "quality", "--all"])
    assert q_args.scan_all is True
    s_args = parser.parse_args(["audit", "security", "--all"])
    assert s_args.scan_all is True
    with pytest.raises(SystemExit):
        parser.parse_args(["audit", "quality", "--sonar-all"])

    # 6. Non-code config-only changes (.gitignore / .vibetrace.toml) keep fast 0-finding hint
    untracked.unlink()
    (git_repo / ".vibetrace.toml").write_text("[project]\nname = 'git_repo'\n", encoding="utf-8")
    rep_non_code = QualityService.audit_project(db=None, project_root=git_repo)
    assert rep_non_code.scope_mode == "changed"
    assert rep_non_code.total_findings == 0
    assert rep_non_code.scope_note is not None
    assert "--all" in rep_non_code.scope_note


def test_quality_audit_batches_node_queries_and_caches_file_reads(
    tmp_path: Path, monkeypatch: object
) -> None:
    """QualityService.audit_project batches node lookups and reads each file at most once."""
    import sqlite3
    from collections import Counter
    from typing import Any

    import pytest

    from vibetrace.indexer.db import IndexerDB, Node
    from vibetrace.quality import service as quality_service_mod
    from vibetrace.quality.models import QualityFinding

    mp: pytest.MonkeyPatch = monkeypatch  # type: ignore[assignment]
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True)

    # Create 3 source files, each with 2 functions and 1 inline-suppressed line
    file_contents = {
        "src/alpha.py": (
            "def alpha_one():\n"
            "    x = 1\n"
            "    return x\n"
            "\n"
            "def alpha_two():\n"
            "    # vibetrace:ignore[S1066]: intentional\n"
            "    y = 2\n"
            "    return y\n"
        ),
        "src/beta.py": (
            "def beta_one():\n    x = 1\n    return x\n\ndef beta_two():\n    y = 2\n    return y\n"
        ),
        "src/gamma.py": (
            "def gamma_one():\n"
            "    x = 1\n"
            "    return x\n"
            "\n"
            "def gamma_two():\n"
            "    y = 2\n"
            "    return y\n"
        ),
    }
    for rel_path, content in file_contents.items():
        (tmp_path / rel_path).write_text(content, encoding="utf-8")

    # Populate a disk-backed IndexerDB with function nodes for all 3 files
    db = IndexerDB(str(tmp_path / "index.db"))
    nodes = [
        Node(
            id="alpha_one",
            name="alpha_one",
            qualified_name="alpha.alpha_one",
            kind="function",
            file_path="src/alpha.py",
            start_line=1,
            end_line=3,
        ),
        Node(
            id="alpha_two",
            name="alpha_two",
            qualified_name="alpha.alpha_two",
            kind="function",
            file_path="src/alpha.py",
            start_line=5,
            end_line=8,
        ),
        Node(
            id="beta_one",
            name="beta_one",
            qualified_name="beta.beta_one",
            kind="function",
            file_path="src/beta.py",
            start_line=1,
            end_line=3,
        ),
        Node(
            id="beta_two",
            name="beta_two",
            qualified_name="beta.beta_two",
            kind="function",
            file_path="src/beta.py",
            start_line=5,
            end_line=7,
        ),
        Node(
            id="gamma_one",
            name="gamma_one",
            qualified_name="gamma.gamma_one",
            kind="function",
            file_path="src/gamma.py",
            start_line=1,
            end_line=3,
        ),
        Node(
            id="gamma_two",
            name="gamma_two",
            qualified_name="gamma.gamma_two",
            kind="function",
            file_path="src/gamma.py",
            start_line=5,
            end_line=7,
        ),
    ]
    db.batch_save_workspace_index([("src/bulk.py", "h1", nodes, [], None, None)])

    def _mk_finding(
        fid: str, file_path: str, line: int, status: str = "UNAPPROVED"
    ) -> QualityFinding:
        return QualityFinding(
            id=fid,
            rule_id="python:S1066",
            rspec_id="RSPEC-1066",
            category=QualityCategory.CODE_SMELL,
            severity=QualitySeverity.MEDIUM,
            title="Synthetic finding",
            message="Synthetic test finding",
            file_path=file_path,
            start_line=line,
            end_line=line,
            symbol_name=None,
            status=status,
            code_hash=f"hash_{fid}",
        )

    # Multiple findings per file (no symbol_name) + missing-file + pre-approved finding
    findings_by_file: dict[str, list[QualityFinding]] = {
        "src/alpha.py": [
            _mk_finding("F-A1", "src/alpha.py", 2),
            _mk_finding("F-A2", "src/alpha.py", 3),
            _mk_finding("F-A3", "src/alpha.py", 7),  # inline-suppressed
            _mk_finding("F-A4", "./src/alpha.py", 8),  # unnormalized duplicate path
        ],
        "src/beta.py": [
            _mk_finding("F-B1", "src/beta.py", 2),
            _mk_finding("F-B2", "src/beta.py", 6),
            _mk_finding("F-B3", "src/beta.py", 7),
            # Multiple findings pointing to a non-existent file to verify None caching
            _mk_finding("F-M1", "src/missing.py", 1),
            _mk_finding("F-M2", "src/missing.py", 2),
            _mk_finding("F-M3", "src/missing.py", 3),
        ],
        "src/gamma.py": [
            _mk_finding("F-G1", "src/gamma.py", 2),
            _mk_finding("F-G2", "src/gamma.py", 6),
            _mk_finding("F-G3", "src/gamma.py", 7, status="APPROVED"),
        ],
    }

    def fake_audit_single_file(
        file_path: Path,
        project_root: Path,
        complexity_threshold: int,
        decl_rules: Any = None,
    ) -> tuple[list[Any], list[QualityFinding]]:
        rel = file_path.relative_to(project_root).as_posix()
        return [], findings_by_file.get(rel, [])

    mp.setattr(quality_service_mod, "_audit_single_file", fake_audit_single_file)
    mp.setattr(quality_service_mod.RuffAdapter, "is_available", lambda *a, **kw: False)
    mp.setattr(quality_service_mod.PyrightAdapter, "is_available", lambda *a, **kw: False)
    mp.setattr(quality_service_mod.DeclarativeQualityRuleManager, "get_rules", lambda **kw: [])
    mp.setattr(db, "get_uncalled_private_functions", lambda **kw: [])

    real_connect = sqlite3.connect
    real_read_text = Path.read_text
    real_is_file = Path.is_file

    connect_calls = 0
    read_counts: Counter[Path] = Counter()
    missing_is_file_calls = 0

    def spy_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        nonlocal connect_calls
        connect_calls += 1
        return real_connect(*args, **kwargs)

    def spy_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        read_counts[self.resolve()] += 1
        return real_read_text(self, *args, **kwargs)

    def spy_is_file(self: Path) -> bool:
        nonlocal missing_is_file_calls
        if self.name == "missing.py":
            missing_is_file_calls += 1
        return real_is_file(self)

    mp.setattr(sqlite3, "connect", spy_connect)
    mp.setattr(Path, "read_text", spy_read_text)
    mp.setattr(Path, "is_file", spy_is_file)

    report = QualityService.audit_project(db=db, project_root=tmp_path, scan_all=True)

    # At most 1 SQLite connection opened for symbol lookup across all 13 findings
    assert connect_calls == 1

    # Each existing source file read at most once during inline suppression checks
    for rel_path in file_contents:
        resolved = (tmp_path / rel_path).resolve()
        assert read_counts[resolved] == 1, f"{rel_path} was read {read_counts[resolved]} times"

    # Missing file checked only once (cached as None) across all 3 missing-file findings
    assert missing_is_file_calls == 1

    # Verify symbol resolution and inline suppression accuracy
    by_id = {f.id: f for f in report.findings}
    assert by_id["F-A1"].symbol_name == "alpha_one"
    assert by_id["F-A2"].symbol_name == "alpha_one"
    assert by_id["F-A3"].symbol_name == "alpha_two"
    assert by_id["F-A3"].status == "APPROVED"
    assert by_id["F-A3"].tag == "inline-comment"
    assert by_id["F-A4"].symbol_name == "alpha_two"
    assert by_id["F-A4"].status == "APPROVED"
    assert by_id["F-B1"].symbol_name == "beta_one"
    assert by_id["F-B2"].symbol_name == "beta_two"
    assert by_id["F-G1"].symbol_name == "gamma_one"
    assert by_id["F-G2"].symbol_name == "gamma_two"
    assert by_id["F-M1"].symbol_name is None


def test_quality_audit_endpoint_readonly_by_default_and_persists_when_requested(
    tmp_path: Path,
) -> None:
    from unittest.mock import patch

    from tests.api_test_helpers import AuthenticatedTestClient as TestClient
    from vibetrace.indexer.db import IndexerDB
    from vibetrace.server_api import app

    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True)
    sample_py = src_dir / "sample.py"
    sample_py.write_text(
        "def check_file(file):\n"
        "    if file.is_valid():\n"
        "        if file.is_file():\n"
        "            return True\n"
        "    return False\n",
        encoding="utf-8",
    )
    db = IndexerDB(str(tmp_path / "test.db"))
    reports_dir = tmp_path / ".vibetrace" / "reports"

    with (
        patch("vibetrace.server_api.db", db),
        patch("vibetrace.server_api.project_root", tmp_path),
    ):
        client = TestClient(app)

        # Default GET is read-only and writes zero files under .vibetrace/reports/
        resp_readonly = client.get(
            "/api/quality/audit", params={"file_path": "src/sample.py", "threshold": "15"}
        )
        assert resp_readonly.status_code == 200
        assert resp_readonly.json()["total_findings"] >= 1
        assert not reports_dir.exists()

        # Explicit persist_report=true writes markdown report files
        resp_persist = client.get(
            "/api/quality/audit",
            params={
                "file_path": "src/sample.py",
                "threshold": "15",
                "persist_report": "true",
            },
        )
        assert resp_persist.status_code == 200
        qual_reports = list((reports_dir / "quality").glob("*.md"))
        assert len(qual_reports) >= 1
