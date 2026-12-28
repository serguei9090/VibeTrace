"""Quality & Maintainability Audit Service coordinating complexity and smells analyzers."""

from __future__ import annotations

import hashlib
import logging
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.db_queries import _clean_path
from vibetrace.quality.adapters.biome import BiomeAdapter
from vibetrace.quality.adapters.golang_lint import GolangLintAdapter
from vibetrace.quality.adapters.php_stan import PhpStanAdapter
from vibetrace.quality.adapters.python_pyright import PyrightAdapter
from vibetrace.quality.adapters.python_ruff import RuffAdapter
from vibetrace.quality.adapters.rubocop import RuboCopAdapter
from vibetrace.quality.adapters.rust_clippy import CargoClippyAdapter
from vibetrace.quality.adapters.shellcheck import ShellCheckAdapter
from vibetrace.quality.adapters.sonar_lint import (
    SonarLintAdapter,
    extract_rspec_short,
    filter_sonar_targets,
)
from vibetrace.quality.adapters.sql_fluff import SqlFluffAdapter
from vibetrace.quality.adapters.typescript_tsc import TypeScriptAdapter
from vibetrace.quality.baseline import QualityBaselineManager
from vibetrace.quality.collector import (
    check_inline_suppression as _check_inline_suppression,
)
from vibetrace.quality.collector import (
    collect_source_files as _collect_source_files,
)
from vibetrace.quality.complexity import (
    FunctionComplexity,
    analyze_python_complexities,
)
from vibetrace.quality.css_analyzer import analyze_css_quality
from vibetrace.quality.declarative_rules import (
    DeclarativeQualityRule,
    DeclarativeQualityRuleManager,
)
from vibetrace.quality.docker_analyzer import analyze_docker_quality
from vibetrace.quality.k8s_analyzer import analyze_k8s_quality
from vibetrace.quality.literal_duplication import analyze_literal_duplications
from vibetrace.quality.models import (
    QualityAuditReport,
    QualityCategory,
    QualityExceptionRecord,
    QualityFinding,
    QualitySeverity,
)
from vibetrace.quality.rules import get_rule_spec
from vibetrace.quality.smells import analyze_python_smells
from vibetrace.security.regex_analyzer import analyze_regex_quality
from vibetrace.taxonomy import CweTaxonomyManager

logger = logging.getLogger(__name__)

_LANG_PREFIX_MAP: dict[str, str] = {
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
    ".phtml": "php",
    ".rb": "ruby",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
}


def _audit_single_file(
    file_path: Path,
    project_root: Path,
    complexity_threshold: int,
    decl_rules: list[DeclarativeQualityRule] | None = None,
) -> tuple[list[FunctionComplexity], list[QualityFinding]]:
    """Analyzes a single source file (.py, .css, .ts, .tsx, Dockerfile) for quality smells."""
    try:
        rel_path = file_path.relative_to(project_root).as_posix()
    except ValueError:
        rel_path = file_path.as_posix()

    try:
        source_code = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], []

    source_lines = source_code.splitlines()
    lower_name = file_path.name.lower()
    lower_suffix = file_path.suffix.lower()

    comps: list[FunctionComplexity] = []
    findings: list[QualityFinding] = []

    if lower_suffix == ".css":
        findings = analyze_css_quality(file_path=rel_path, source_code=source_code)
    elif lower_suffix in _LANG_PREFIX_MAP:
        from vibetrace.indexer.parsers import ParserFactory
        from vibetrace.quality.treesitter_complexity import analyze_treesitter_quality

        lang_prefix = _LANG_PREFIX_MAP[lower_suffix]
        parser = ParserFactory.get_parser(file_path.as_posix())
        if parser:
            try:
                tree = parser.parse(source_code.encode("utf-8", errors="replace"))
                comps, findings = analyze_treesitter_quality(
                    tree.root_node,
                    file_path=rel_path,
                    source_lines=source_lines,
                    complexity_threshold=complexity_threshold,
                    language_prefix=lang_prefix,
                )
            except Exception:
                comps, findings = [], []
    elif lower_suffix in (
        ".json",
        ".jsonc",
        ".sh",
        ".bash",
        ".sql",
    ):
        # Delegated to specialized sub-engine adapters
        findings = []
    elif lower_suffix in (".yaml", ".yml"):
        findings = analyze_k8s_quality(file_path=rel_path, source_code=source_code)
    elif lower_name == "dockerfile" or lower_name.startswith("dockerfile."):
        findings = analyze_docker_quality(file_path=rel_path, source_code=source_code)
    else:
        file_comps, comp_findings = analyze_python_complexities(
            file_path=rel_path,
            source_code=source_code,
            threshold=complexity_threshold,
        )
        comps = file_comps
        findings.extend(comp_findings)

        # Ingest duplicated string literals (RSPEC-1192)
        literal_findings = analyze_literal_duplications(
            file_path=rel_path,
            source_code=source_code,
        )
        findings.extend(literal_findings)

        # Ingest regex maintainability & runtime smells (RSPEC-6353, RSPEC-5843, RSPEC-8786)
        regex_findings = analyze_regex_quality(
            file_path=rel_path,
            source_code=source_code,
        )
        for rf in regex_findings:
            if rf.rule_id in ("python:S6353", "python:S5843", "python:S8786"):
                findings.append(
                    QualityFinding(
                        id=f"QUAL-{rf.rule_id.split(':')[-1]}-{rf.code_hash[:12]}",
                        rule_id=rf.rule_id,
                        rspec_id=f"RSPEC-{rf.rule_id.split(':')[-1][1:]}",
                        category=QualityCategory.CODE_SMELL,
                        severity=(
                            QualitySeverity.LOW
                            if rf.rule_id == "python:S6353"
                            else (
                                QualitySeverity.HIGH
                                if rf.rule_id == "python:S8786"
                                else QualitySeverity.MEDIUM
                            )
                        ),
                        title=rf.title,
                        message=rf.message,
                        file_path=rf.file_path,
                        start_line=rf.start_line,
                        end_line=rf.end_line,
                        symbol_name=rf.symbol_name,
                        code_hash=rf.code_hash,
                        non_compliant_snippet=rf.non_compliant_snippet,
                        compliant_snippet=rf.compliant_snippet,
                        remediation_guidance=rf.remediation_guidance,
                    )
                )

        smell_findings = analyze_python_smells(
            file_path=rel_path,
            source_code=source_code,
        )
        findings.extend(smell_findings)

    if decl_rules:
        decl_findings = DeclarativeQualityRuleManager.scan_file_with_rules(
            rel_path, project_root, decl_rules
        )
        findings.extend(decl_findings)

    for f in findings:
        _check_inline_suppression(f, source_lines)

    return comps, findings


class QualityService:
    """High-level service coordinating code quality and cognitive complexity audits."""

    @classmethod
    def audit_project(
        cls,
        db: IndexerDB | None,
        project_root: Path,
        file_filter: str | None = None,
        file_list: list[str] | None = None,
        complexity_threshold: int = 15,
        include_tests: bool = False,
        typecheck: bool = False,
        enable_sonar: bool = False,
        scan_all: bool = False,
        allow_local_tools: bool = False,
        max_workers: int | None = None,
    ) -> QualityAuditReport:
        """Audits project source files for cognitive complexity and clean code smells."""
        from vibetrace.indexer.git_utils import resolve_git_audit_scope

        scope_mode, scope_note, effective_file_list, empty_fast_exit = resolve_git_audit_scope(
            project_root=project_root,
            file_filter=file_filter,
            file_list=file_list,
            scan_all=scan_all,
        )
        if empty_fast_exit:
            return QualityAuditReport(scope_mode=scope_mode, scope_note=scope_note)

        raw_findings: list[QualityFinding] = []
        all_complexities: list[FunctionComplexity] = []

        target_files = _collect_source_files(
            project_root=project_root,
            file_filter=file_filter,
            file_list=effective_file_list,
            include_tests=include_tests,
        )
        if scope_mode == "changed" and not target_files:
            return QualityAuditReport(
                scope_mode=scope_mode,
                scope_note="No changed source files to scan (pass --all for whole repository).",
            )

        decl_rules = DeclarativeQualityRuleManager.get_rules(db=db)

        for file_path in target_files:
            file_comps, file_findings = _audit_single_file(
                file_path=file_path,
                project_root=project_root,
                complexity_threshold=complexity_threshold,
                decl_rules=decl_rules,
            )
            all_complexities.extend(file_comps)
            raw_findings.extend(file_findings)

        # Collect enabled external linter sub-engine jobs in declaration order
        from vibetrace.config import clamp_audit_workers, load_config

        cfg = load_config(project_root)
        effective_workers = clamp_audit_workers(
            max_workers if max_workers is not None else cfg.quality.max_workers
        )

        adapter_jobs: list[Callable[[], list[QualityFinding]]] = []

        def _make_adapter_job(engine: Any, files: list[Path]) -> Callable[[], list[QualityFinding]]:
            def _run() -> list[QualityFinding]:
                try:
                    if engine.is_available(project_root):
                        return engine.audit_project(project_root, files)
                    return []
                except Exception as err:
                    logger.warning(
                        "Quality adapter '%s' failed: %s",
                        getattr(engine, "name", type(engine).__name__),
                        err,
                    )
                    return []

            return _run

        # Batch execute native linter sub-engines (Ruff, Pyright) if available
        py_files = [p for p in target_files if p.suffix.lower() == ".py"]
        if py_files:
            adapter_jobs.append(
                _make_adapter_job(RuffAdapter(allow_local_tools=allow_local_tools), py_files)
            )
            adapter_jobs.append(
                _make_adapter_job(PyrightAdapter(allow_local_tools=allow_local_tools), py_files)
            )

        # Batch execute native Biome sub-engine for JS/TS/JSON/CSS if available
        biome_files = [
            p for p in target_files if p.suffix.lower() in BiomeAdapter.SUPPORTED_EXTENSIONS
        ]
        if biome_files:
            adapter_jobs.append(
                _make_adapter_job(BiomeAdapter(allow_local_tools=allow_local_tools), biome_files)
            )

        # Batch execute TypeScript incremental typechecker if requested or configured
        if typecheck:
            supported = TypeScriptAdapter.SUPPORTED_EXTENSIONS
            ts_files = [p for p in target_files if p.suffix.lower() in supported]
            if ts_files:
                adapter_jobs.append(
                    _make_adapter_job(
                        TypeScriptAdapter(allow_local_tools=allow_local_tools), ts_files
                    )
                )

        # Batch execute Go linter sub-engine if available
        go_files = [
            p for p in target_files if p.suffix.lower() in GolangLintAdapter.SUPPORTED_EXTENSIONS
        ]
        if go_files:
            adapter_jobs.append(
                _make_adapter_job(GolangLintAdapter(allow_local_tools=allow_local_tools), go_files)
            )

        # Batch execute Rust Cargo Clippy sub-engine if available
        rust_files = [
            p for p in target_files if p.suffix.lower() in CargoClippyAdapter.SUPPORTED_EXTENSIONS
        ]
        if rust_files:
            adapter_jobs.append(
                _make_adapter_job(
                    CargoClippyAdapter(allow_local_tools=allow_local_tools), rust_files
                )
            )

        # Batch execute PHPStan sub-engine if available
        php_files = [
            p for p in target_files if p.suffix.lower() in PhpStanAdapter.SUPPORTED_EXTENSIONS
        ]
        if php_files:
            adapter_jobs.append(
                _make_adapter_job(PhpStanAdapter(allow_local_tools=allow_local_tools), php_files)
            )

        # Batch execute RuboCop sub-engine if available
        ruby_files = [
            p for p in target_files if p.suffix.lower() in RuboCopAdapter.SUPPORTED_EXTENSIONS
        ]
        if ruby_files:
            adapter_jobs.append(
                _make_adapter_job(RuboCopAdapter(allow_local_tools=allow_local_tools), ruby_files)
            )

        # Batch execute ShellCheck sub-engine if available
        shell_files = [
            p for p in target_files if p.suffix.lower() in ShellCheckAdapter.SUPPORTED_EXTENSIONS
        ]
        if shell_files:
            adapter_jobs.append(_make_adapter_job(ShellCheckAdapter(), shell_files))

        # Batch execute SQLFluff sub-engine if available
        sql_files = [
            p for p in target_files if p.suffix.lower() in SqlFluffAdapter.SUPPORTED_EXTENSIONS
        ]
        if sql_files:
            adapter_jobs.append(
                _make_adapter_job(SqlFluffAdapter(allow_local_tools=allow_local_tools), sql_files)
            )

        # Optional Tier-2 SonarLint Headless Java Engine (--sonar or config.quality.enable_sonar)
        cfg_sonar = cfg.quality.enable_sonar
        if (enable_sonar or cfg_sonar) and target_files:
            sonar_targets = filter_sonar_targets(
                project_root=project_root,
                candidates=target_files,
                file_filter=file_filter,
                file_list=effective_file_list,
                scan_all=True,
            )
            if sonar_targets:
                adapter_jobs.append(_make_adapter_job(SonarLintAdapter(), sonar_targets))

        if adapter_jobs:
            indexed_results: list[list[QualityFinding]] = [[] for _ in adapter_jobs]
            if effective_workers == 1 or len(adapter_jobs) <= 1:
                for idx, job in enumerate(adapter_jobs):
                    indexed_results[idx] = job()
            else:
                pool_workers = min(effective_workers, len(adapter_jobs))
                with ThreadPoolExecutor(max_workers=pool_workers) as executor:
                    indexed_futures = [
                        (idx, executor.submit(job)) for idx, job in enumerate(adapter_jobs)
                    ]
                    for idx, fut in indexed_futures:
                        try:
                            indexed_results[idx] = fut.result()
                        except Exception as err:
                            logger.warning("Quality adapter worker %d failed: %s", idx, err)
                            indexed_results[idx] = []
            for job_findings in indexed_results:
                raw_findings.extend(job_findings)

        # Collect dead / uncalled private functions from Call Graph (RSPEC-1144)
        if db is not None and target_files:
            dead_nodes = db.get_uncalled_private_functions(include_tests=include_tests)
            target_rel_paths = {p.relative_to(project_root).as_posix() for p in target_files}
            for dn in dead_nodes:
                dn_file = dn["file_path"].replace("\\", "/")
                while dn_file.startswith("./"):
                    dn_file = dn_file[2:]
                if target_rel_paths and dn_file not in target_rel_paths:
                    continue
                hash_id = hashlib.sha256(f"{dn_file}:{dn['name']}".encode()).hexdigest()[:12]
                ext = Path(dn_file).suffix.lower()
                if ext in (".php", ".phtml"):
                    prefix = "php"
                elif ext == ".rb":
                    prefix = "ruby"
                else:
                    prefix = "python"
                raw_findings.append(
                    QualityFinding(
                        id=f"QUAL-S1144-{hash_id}",
                        rule_id=f"{prefix}:S1144",
                        rspec_id="RSPEC-1144",
                        category=QualityCategory.MAINTAINABILITY,
                        severity=QualitySeverity.MEDIUM,
                        title=f"Unused private {dn['kind']} '{dn['name']}' should be removed.",
                        message=(
                            f"Private {dn['kind']} '{dn['qualified_name']}' is never called "
                            f"or referenced in the call graph."
                        ),
                        file_path=dn_file,
                        start_line=dn["start_line"] or 1,
                        end_line=dn["end_line"] or dn["start_line"] or 1,
                        symbol_name=dn["qualified_name"],
                        code_hash=hashlib.sha256(dn["name"].encode()).hexdigest(),
                        non_compliant_snippet=dn["signature"] or f"def {dn['name']}(...):",
                        compliant_snippet=None,
                        remediation_guidance=(
                            f"Remove the unused private {dn['kind']} '{dn['name']}' or wire it "
                            f"into caller execution paths."
                        ),
                    )
                )

        # Deduplicate findings by (file_path, start_line, canonical_rspec_short)
        seen_keys: set[tuple[str, int, str]] = set()
        deduped_findings: list[QualityFinding] = []
        for f in raw_findings:
            canonical_rule = extract_rspec_short(f.rspec_id or f.rule_id)
            key = (f.file_path, f.start_line, canonical_rule)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_findings.append(f)
        raw_findings = deduped_findings

        # Correlate symbol and call-graph context with IndexerDB if available
        if db:
            missing_symbol_findings = [f for f in raw_findings if not f.symbol_name]
            if missing_symbol_findings:
                unique_files = list(dict.fromkeys(f.file_path for f in missing_symbol_findings))
                nodes_by_file = db.get_nodes_in_files_batch(unique_files)
                for f in missing_symbol_findings:
                    nodes_in_file = nodes_by_file.get(_clean_path(f.file_path), [])
                    for n in nodes_in_file:
                        s_l = int(n.get("start_line") or 0)
                        e_l = int(n.get("end_line") or 0)
                        if s_l <= f.start_line <= e_l:
                            f.symbol_name = n.get("name")
                            break

        # Check inline comment suppressions on all collected findings
        file_lines_cache: dict[str, list[str] | None] = {}
        for f in raw_findings:
            if f.status != "APPROVED":
                cache_key = _clean_path(f.file_path)
                if cache_key not in file_lines_cache:
                    file_p = project_root / f.file_path
                    try:
                        if file_p.is_file():
                            file_lines_cache[cache_key] = file_p.read_text(
                                encoding="utf-8", errors="replace"
                            ).splitlines()
                        else:
                            file_lines_cache[cache_key] = None
                    except OSError:
                        file_lines_cache[cache_key] = None
                s_lines = file_lines_cache[cache_key]
                if s_lines is not None:
                    _check_inline_suppression(f, s_lines)

        for f in raw_findings:
            spec = get_rule_spec(f.rule_id)
            if spec:
                if spec.cwe_ids and not f.cwe_ids:
                    f.cwe_ids = list(spec.cwe_ids)
                    f.cwe_id = spec.cwe_ids[0]
                if spec.owasp and not f.owasp_category:
                    f.owasp_category = spec.owasp
            CweTaxonomyManager.enrich_finding(f)

        report = QualityBaselineManager.apply_baseline_to_findings(
            findings=raw_findings,
            project_root=project_root,
        )
        report.scope_mode = scope_mode
        report.scope_note = scope_note

        if all_complexities:
            report.average_complexity = sum(c.cognitive_complexity for c in all_complexities) / len(
                all_complexities
            )
            max_comp = max(all_complexities, key=lambda c: c.cognitive_complexity)
            report.max_complexity = max_comp.cognitive_complexity
            report.max_complexity_symbol = max_comp.name

        return report

    @classmethod
    def fix_project(
        cls,
        project_root: Path,
        file_filter: str | None = None,
        file_list: list[str] | None = None,
        include_tests: bool = False,
        allow_local_tools: bool = False,
    ) -> dict[str, Any]:
        """Applies automated safe fixes via Ruff and Biome sub-engines."""
        target_files = _collect_source_files(
            project_root=project_root,
            file_filter=file_filter,
            file_list=file_list,
            include_tests=include_tests,
        )
        results: dict[str, Any] = {"engines": {}, "total_files": len(target_files)}
        py_files = [p for p in target_files if p.suffix.lower() == ".py"]
        if py_files:
            from vibetrace.quality.codemods import QualityCodemodApplier

            codemod_stats: dict[str, int] = {}
            for pf in py_files:
                file_stats = QualityCodemodApplier.fix_file(pf)
                for rule_id, cnt in file_stats.items():
                    codemod_stats[rule_id] = codemod_stats.get(rule_id, 0) + cnt
            if codemod_stats:
                results["codemods"] = codemod_stats

            ruff_engine = RuffAdapter(allow_local_tools=allow_local_tools)
            if ruff_engine.is_available(project_root):
                results["engines"]["ruff"] = ruff_engine.fix_files(project_root, py_files)

        biome_files = [
            p for p in target_files if p.suffix.lower() in BiomeAdapter.SUPPORTED_EXTENSIONS
        ]
        if biome_files:
            biome_engine = BiomeAdapter(allow_local_tools=allow_local_tools)
            if biome_engine.is_available(project_root):
                results["engines"]["biome"] = biome_engine.fix_files(project_root, biome_files)

        go_files = [
            p for p in target_files if p.suffix.lower() in GolangLintAdapter.SUPPORTED_EXTENSIONS
        ]
        if go_files:
            go_engine = GolangLintAdapter(allow_local_tools=allow_local_tools)
            if go_engine.is_available(project_root):
                results["engines"]["golang"] = go_engine.fix_files(project_root, go_files)

        rust_files = [
            p for p in target_files if p.suffix.lower() in CargoClippyAdapter.SUPPORTED_EXTENSIONS
        ]
        if rust_files:
            rust_engine = CargoClippyAdapter(allow_local_tools=allow_local_tools)
            if rust_engine.is_available(project_root):
                results["engines"]["rust"] = rust_engine.fix_files(project_root, rust_files)

        php_files = [
            p for p in target_files if p.suffix.lower() in PhpStanAdapter.SUPPORTED_EXTENSIONS
        ]
        if php_files:
            php_engine = PhpStanAdapter(allow_local_tools=allow_local_tools)
            if php_engine.is_available(project_root):
                results["engines"]["php"] = php_engine.fix_files(project_root, php_files)

        ruby_files = [
            p for p in target_files if p.suffix.lower() in RuboCopAdapter.SUPPORTED_EXTENSIONS
        ]
        if ruby_files:
            rubo_engine = RuboCopAdapter(allow_local_tools=allow_local_tools)
            if rubo_engine.is_available(project_root):
                results["engines"]["ruby"] = rubo_engine.fix_files(project_root, ruby_files)

        sql_files = [
            p for p in target_files if p.suffix.lower() in SqlFluffAdapter.SUPPORTED_EXTENSIONS
        ]
        if sql_files:
            sql_engine = SqlFluffAdapter(allow_local_tools=allow_local_tools)
            if sql_engine.is_available(project_root):
                results["engines"]["sql"] = sql_engine.fix_files(project_root, sql_files)

        return results

    @classmethod
    def apply_auto_comments(
        cls,
        project_root: Path,
        findings: list[QualityFinding],
        rationale: str = "Vibecoding approved",
    ) -> int:
        """Injects inline suppression comments above flagged AST nodes."""
        by_file: dict[str, list[QualityFinding]] = defaultdict(list)
        for f in findings:
            if f.status in ("UNAPPROVED", "MODIFIED_CODE"):
                by_file[f.file_path].append(f)

        commented_count = 0
        resolved_root = project_root.resolve()
        for rel_path, file_findings in by_file.items():
            abs_path = (project_root / rel_path).resolve()
            if not abs_path.is_file() or not abs_path.is_relative_to(resolved_root):
                continue
            lines = abs_path.read_text(encoding="utf-8").splitlines()
            sorted_f = sorted(file_findings, key=lambda x: x.start_line, reverse=True)
            for f in sorted_f:
                idx = max(0, f.start_line - 1)
                indent = ""
                if idx < len(lines):
                    line_text = lines[idx]
                    indent = line_text[: len(line_text) - len(line_text.lstrip())]
                rule_short = f.rule_id.split(":")[-1]
                comment_line = f"{indent}# vibetrace:ignore[{rule_short}]: {rationale}  # NOSONAR"
                lines.insert(idx, comment_line)
                commented_count += 1
            try:
                abs_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            except OSError:
                continue

        return commented_count

    @classmethod
    def record_exception(
        cls,
        project_root: Path,
        record: QualityExceptionRecord | None = None,
        **kwargs: Any,
    ) -> None:
        """Records an approved quality exception in .vibetrace/quality.toml."""
        QualityBaselineManager.record_exception(
            project_root=project_root,
            record=record,
            **kwargs,
        )

    @classmethod
    def record_exceptions_batch(
        cls,
        project_root: Path,
        records: list[QualityExceptionRecord],
    ) -> int:
        """Records a batch of approved quality exceptions in .vibetrace/quality.toml."""
        return QualityBaselineManager.record_exceptions_batch(
            project_root=project_root,
            records=records,
        )
