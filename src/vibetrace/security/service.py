"""Orchestrator service for scanning project files and evaluating security baselines."""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from vibetrace.indexer.db import IndexerDB
from vibetrace.security.ast_scanner import AstSecurityScanner
from vibetrace.security.baseline import SecurityBaselineManager
from vibetrace.security.git_secret_scanner import GitSecretScanner
from vibetrace.security.iac_scanner import IacScanner
from vibetrace.security.lockfile_parser import LockfileParser
from vibetrace.security.models import SecurityAuditReport, SecurityFinding
from vibetrace.security.osv_client import OsvClient
from vibetrace.security.path_utils import resolve_confined_path
from vibetrace.security.regex_analyzer import analyze_regex_quality
from vibetrace.security.rule_sync import RuleCatalogManager
from vibetrace.security.sarif_ingest import SarifIngestEngine
from vibetrace.security.taint_engine import TaintEngine
from vibetrace.taxonomy import CweTaxonomyManager

logger = logging.getLogger(__name__)


class SecurityService:
    """Provides high-level security audit and exception recording workflows."""

    _DEPENDENCY_FILENAMES = frozenset(
        {
            "package.json",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "bun.lock",
            "bun.lockb",
            "requirements.txt",
            "poetry.lock",
            "uv.lock",
            "pyproject.toml",
            "go.mod",
            "Cargo.lock",
            "composer.lock",
            "Gemfile.lock",
        }
    )
    _CONTAINER_FILENAMES = frozenset(
        {
            "dockerfile",
            "docker-compose.yml",
            "docker-compose.yaml",
            "compose.yml",
            "compose.yaml",
        }
    )

    @classmethod
    def _is_scannable_changed_file(cls, rel_path: str) -> bool:
        """Return True if a changed file is a source, IaC, or dependency file worth auditing."""
        from vibetrace.indexer.parsers import ParserFactory
        from vibetrace.quality.collector import SUPPORTED_EXTS

        p = Path(rel_path)
        name_lower = p.name.lower()
        if (
            p.name in cls._DEPENDENCY_FILENAMES
            or name_lower in cls._CONTAINER_FILENAMES
            or name_lower.startswith("dockerfile")
        ):
            return True
        suffix = p.suffix.lower()
        return (
            suffix in ParserFactory.SUPPORTED_EXTENSIONS
            or suffix in SUPPORTED_EXTS
            or suffix
            in (
                ".tf",
                ".tfvars",
                ".hcl",
                ".xml",
                ".gradle",
                ".kts",
            )
        )

    @staticmethod
    def _is_test_path(
        rel_path: str,
        project_root: Path | None = None,
        exclude_spec: object | None = None,
    ) -> bool:
        norm = rel_path.replace("\\", "/")
        parts = norm.lower().split("/")
        if any(p in ("tests", "test", "e2e", "__tests__", "fixtures") for p in parts[:-1]):
            return True
        fname = parts[-1]
        if (
            fname.startswith("test_")
            or fname == "conftest.py"
            or fname.endswith(
                (
                    "_test.py",
                    "_test.go",
                    ".spec.ts",
                    ".test.ts",
                    ".spec.tsx",
                    ".test.tsx",
                    ".spec.js",
                    ".test.js",
                )
            )
        ):
            return True
        if exclude_spec is not None:
            return bool(exclude_spec.match_file(norm))  # type: ignore[attr-defined]
        if project_root is not None:
            try:
                import pathspec

                from vibetrace.config import load_config

                cfg = load_config(project_root)
                patterns = [*cfg.indexer.exclude_patterns, *cfg.quality.exclude_patterns]
                spec = pathspec.PathSpec.from_lines("gitignore", patterns)
                if spec.match_file(norm):
                    return True
            except Exception:
                pass
        return False

    @staticmethod
    def _resolve_confined_path(
        project_root: Path,
        candidate: str | Path,
        *,
        label: str = "File path",
    ) -> Path:
        """Resolve *candidate* within *project_root* or raise ValueError."""
        return resolve_confined_path(project_root, candidate, label=label)

    @classmethod
    def audit_project(
        cls,
        db: IndexerDB,
        project_root: Path,
        file_filter: str | None = None,
        file_list: list[str] | None = None,
        check_dependencies: bool = True,
        force_update_cves: bool = False,
        analyze_taint: bool = True,
        include_tests: bool = False,
        git_commit_depth: int = 10,
        sarif_file: str | Path | None = None,
        enable_trivy: bool = True,
        enable_semgrep: bool = True,
        enable_sonar: bool = False,
        scan_all: bool = False,
        image_tag: str | None = None,
        max_workers: int | None = None,
    ) -> SecurityAuditReport:
        """Runs AST security scanner and lockfile CVE checks, then applies Git baseline."""
        if image_tag is not None:
            from vibetrace.security.adapters.trivy import validate_image_tag

            image_tag = validate_image_tag(image_tag)

        resolved_root = project_root.resolve()
        resolved_filter: Path | None = None
        effective_file_filter: str | None = None
        if file_filter:
            resolved_filter = cls._resolve_confined_path(
                project_root, file_filter, label="File filter path"
            )
            effective_file_filter = resolved_filter.relative_to(resolved_root).as_posix()

        from vibetrace.indexer.git_utils import resolve_git_audit_scope

        scope_mode, scope_note, effective_file_list, empty_fast_exit = resolve_git_audit_scope(
            project_root=project_root,
            file_filter=effective_file_filter,
            file_list=file_list,
            scan_all=scan_all,
        )
        if empty_fast_exit and not sarif_file and not image_tag:
            return SecurityAuditReport(scope_mode=scope_mode, scope_note=scope_note)

        findings: list[SecurityFinding] = []

        from vibetrace.config import clamp_audit_workers, load_config

        cfg = load_config(project_root)
        effective_workers = clamp_audit_workers(
            max_workers if max_workers is not None else cfg.security.max_workers
        )
        effective_include_tests = include_tests or cfg.quality.include_tests
        exclude_spec = None
        try:
            import pathspec

            patterns = [*cfg.indexer.exclude_patterns, *cfg.quality.exclude_patterns]
            if patterns:
                exclude_spec = pathspec.PathSpec.from_lines("gitignore", patterns)
        except Exception:
            exclude_spec = None

        def _confine_paths(candidates: list[str]) -> list[str]:
            confined: list[str] = []
            for cand in candidates:
                try:
                    resolved_p = cls._resolve_confined_path(project_root, cand)
                except ValueError:
                    continue
                confined.append(resolved_p.relative_to(resolved_root).as_posix())
            return confined

        if effective_file_list is not None:
            effective_file_list = _confine_paths(effective_file_list)

        if resolved_filter is not None and effective_file_filter is not None:
            if resolved_filter.is_dir():
                with db._get_conn() as conn:
                    rows = conn.execute(
                        "SELECT DISTINCT file_path FROM nodes WHERE file_path IS NOT NULL"
                    ).fetchall()
                if effective_file_filter == ".":
                    raw_in_dir = [r[0] for r in rows if r[0]]
                else:
                    raw_in_dir = [
                        r[0]
                        for r in rows
                        if r[0]
                        and (
                            r[0].replace("\\", "/") == effective_file_filter
                            or r[0].replace("\\", "/").startswith(f"{effective_file_filter}/")
                        )
                    ]
                in_dir = _confine_paths(raw_in_dir)
                target_files = (
                    in_dir
                    if effective_include_tests
                    else [f for f in in_dir if not cls._is_test_path(f, exclude_spec=exclude_spec)]
                )
            else:
                target_files = [effective_file_filter]
        elif effective_file_list is not None:
            target_files = (
                effective_file_list
                if effective_include_tests
                else [
                    f
                    for f in effective_file_list
                    if not cls._is_test_path(f, exclude_spec=exclude_spec)
                ]
            )
        else:
            with db._get_conn() as conn:
                cursor = conn.execute(
                    "SELECT DISTINCT file_path FROM nodes WHERE file_path IS NOT NULL"
                )
                rows = cursor.fetchall()
                all_files = _confine_paths([r[0] for r in rows if r[0]])
            if effective_include_tests:
                target_files = all_files
            else:
                non_tests = [
                    f for f in all_files if not cls._is_test_path(f, exclude_spec=exclude_spec)
                ]
                target_files = non_tests if non_tests else all_files

        if (
            scope_mode == "changed"
            and not sarif_file
            and not image_tag
            and not any(cls._is_scannable_changed_file(f) for f in target_files)
        ):
            return SecurityAuditReport(
                scope_mode=scope_mode,
                scope_note="No changed source files to scan (pass --all for whole repository).",
            )

        # 1. Source code AST + declarative rule catalog inspection
        decl_rules = RuleCatalogManager.sync_and_load_rules(
            db=db, project_root=project_root, force_update=force_update_cves
        )
        for f_path in target_files:
            try:
                full_p = cls._resolve_confined_path(project_root, f_path)
            except ValueError:
                continue
            file_findings = AstSecurityScanner.scan_file(f_path, project_root)
            file_findings.extend(
                RuleCatalogManager.scan_file_with_rules(f_path, project_root, decl_rules)
            )
            # Regex Quality, ReDoS (CWE-1333), and S6353 inspection
            if f_path.endswith(".py") and full_p.is_file():
                try:
                    src_text = full_p.read_text(encoding="utf-8", errors="replace")
                    file_findings.extend(analyze_regex_quality(f_path, src_text))
                except OSError:
                    pass
            findings.extend(file_findings)

        # 1b. Call-graph + intra-procedural Def-Use reachability from untrusted entry points
        if analyze_taint:
            findings = TaintEngine.analyze(
                db,
                findings,
                frozenset(SecurityBaselineManager.load_sanitizers(project_root)),
                project_root=project_root,
            )

        changed_rel_set = {p.replace("\\", "/").lstrip("./") for p in (effective_file_list or [])}
        has_changed_dep = any(Path(p).name in cls._DEPENDENCY_FILENAMES for p in changed_rel_set)
        has_changed_container = any(
            Path(p).name.lower() in cls._CONTAINER_FILENAMES
            or Path(p).name.lower().startswith("dockerfile.")
            or Path(p).suffix.lower() in (".yaml", ".yml", ".tf")
            for p in changed_rel_set
        )

        # 1c. Zero-dependency IaC scanning (Dockerfile, docker-compose, K8s, GitHub Actions)
        iac_findings = IacScanner.scan_project(project_root, file_filter=effective_file_filter)
        if scope_mode == "changed" and not file_filter:
            iac_findings = [
                f
                for f in iac_findings
                if f.file_path.replace("\\", "/").lstrip("./") in changed_rel_set
            ]
        findings.extend(iac_findings)

        # Validate external SARIF path boundary synchronously before launching workers
        sarif_p: Path | None = None
        if sarif_file:
            sarif_p = Path(sarif_file)
            if not sarif_p.is_absolute():
                sarif_p = (project_root / sarif_p).resolve()
            else:
                sarif_p = sarif_p.resolve()
            if not sarif_p.is_relative_to(project_root.resolve()):
                raise ValueError("SARIF file path escapes project root boundary")

        # Collect enabled external I/O stages in declaration order
        stage_jobs: list[tuple[str, Callable[[], list[SecurityFinding]]]] = []

        def _make_stage_job(
            stage_name: str, fn: Callable[[], list[SecurityFinding]]
        ) -> Callable[[], list[SecurityFinding]]:
            def _run() -> list[SecurityFinding]:
                try:
                    return fn()
                except Exception as err:
                    logger.warning("Security stage '%s' failed: %s", stage_name, err)
                    return []

            return _run

        # 1d. Gitleaks-style Secret & Shannon Entropy scanning (working tree + last N commits)
        if not file_filter and scope_mode == "all":
            stage_jobs.append(
                (
                    "git_secret",
                    _make_stage_job(
                        "git_secret",
                        lambda: GitSecretScanner.scan_repository(
                            project_root=project_root,
                            commit_depth=git_commit_depth,
                            include_tests=include_tests,
                        ),
                    ),
                )
            )

        # 2. Dependency lockfile CVE scanning (Google OSV)
        if check_dependencies and not file_filter and (scope_mode == "all" or has_changed_dep):

            def _run_osv_stage() -> list[SecurityFinding]:
                packages = LockfileParser.parse_all_lockfiles(project_root)
                if not packages:
                    return []
                cve_findings = OsvClient.query_vulnerabilities(
                    packages=packages,
                    db=db,
                    force_update=force_update_cves,
                )
                if cve_findings:
                    try:
                        from vibetrace.security.dep_graph import (
                            DependencyGraphBuilder,
                            normalize_package_name,
                        )

                        dep_graph = DependencyGraphBuilder.build(project_root)
                        for cf in cve_findings:
                            if cf.symbol_name:
                                norm_name = normalize_package_name(cf.symbol_name)
                                if norm_name not in dep_graph.direct_roots:
                                    chains = dep_graph.resolve_why(norm_name)
                                    if chains:
                                        chain_str = " -> ".join(chains[0].path)
                                        cf.remediation_guidance = (
                                            f"{cf.remediation_guidance}\n\n"
                                            f"**Transitive Root Cause:** `{chain_str}` "
                                            f"(via direct parent `{chains[0].root_package}`). "
                                            f"Upgrade `{chains[0].root_package}` to resolve."
                                        )
                    except Exception:
                        pass
                return cve_findings

            stage_jobs.append(("osv", _make_stage_job("osv", _run_osv_stage)))

        # Ingest external SARIF findings (Semgrep, Sonar, CodeQL) if provided
        if sarif_file:
            resolved_sarif_p = cls._resolve_confined_path(
                project_root, sarif_file, label="SARIF file path"
            )
            stage_jobs.append(
                (
                    "sarif",
                    _make_stage_job(
                        "sarif",
                        lambda: SarifIngestEngine.parse_sarif_file(
                            resolved_sarif_p, project_root, db=db
                        ),
                    ),
                )
            )

        # 3. Optional deep container OS and image scanning via Trivy
        if enable_trivy and not file_filter:

            def _run_trivy_stage() -> list[SecurityFinding]:
                from vibetrace.security.adapters.trivy import TrivyAdapter

                if image_tag:
                    return TrivyAdapter.scan_image(image_tag, project_root, db=db)
                if (
                    (scope_mode == "all" or has_changed_container)
                    and TrivyAdapter.has_container_configs(project_root)
                    and TrivyAdapter.is_available()
                ):
                    return TrivyAdapter.scan_filesystem(project_root, db=db)
                return []

            stage_jobs.append(("trivy", _make_stage_job("trivy", _run_trivy_stage)))

        # 4. Optional external Semgrep CLI SAST adapter (deduplicated against native findings)
        if enable_semgrep and not sarif_file and (target_files or scope_mode == "all"):

            def _run_semgrep_stage() -> list[SecurityFinding]:
                from vibetrace.security.adapters.semgrep import SemgrepAdapter

                if not SemgrepAdapter.is_available():
                    return []
                return SemgrepAdapter.scan_project(
                    project_root=project_root,
                    db=db,
                    target_files=(
                        target_files if (file_filter or effective_file_list is not None) else None
                    ),
                )

            stage_jobs.append(("semgrep", _make_stage_job("semgrep", _run_semgrep_stage)))

        # 5. Optional Tier-2 SonarLint Headless Java Engine (--sonar or config.quality.enable_sonar)
        if (enable_sonar or cfg.quality.enable_sonar) and target_files:
            from vibetrace.quality.adapters.sonar_lint import (
                SonarLintAdapter,
                filter_sonar_targets,
            )

            sonar_candidates: list[Path] = []
            for f in target_files:
                try:
                    sonar_candidates.append(cls._resolve_confined_path(project_root, f))
                except ValueError:
                    continue
            sonar_paths = filter_sonar_targets(
                project_root=project_root,
                candidates=sonar_candidates,
                file_filter=effective_file_filter,
                file_list=effective_file_list,
                scan_all=True,
            )
            if sonar_paths:

                def _run_sonar_stage() -> list[SecurityFinding]:
                    sonar_engine = SonarLintAdapter()
                    if not sonar_engine.is_available(project_root):
                        return []
                    return sonar_engine.scan_security_findings(
                        project_root=project_root,
                        target_files=[
                            p.relative_to(resolved_root).as_posix()
                            if p.is_relative_to(resolved_root)
                            else str(p)
                            for p in sonar_paths
                        ],
                    )

                stage_jobs.append(("sonar", _make_stage_job("sonar", _run_sonar_stage)))

        if stage_jobs:
            indexed_stage_results: list[list[SecurityFinding]] = [[] for _ in stage_jobs]
            if effective_workers == 1 or len(stage_jobs) <= 1:
                for idx, (_, job) in enumerate(stage_jobs):
                    indexed_stage_results[idx] = job()
            else:
                pool_workers = min(effective_workers, len(stage_jobs))
                with ThreadPoolExecutor(max_workers=pool_workers) as executor:
                    indexed_futures = [
                        (idx, executor.submit(job)) for idx, (_, job) in enumerate(stage_jobs)
                    ]
                    for idx, fut in indexed_futures:
                        try:
                            indexed_stage_results[idx] = fut.result()
                        except Exception as err:
                            logger.warning("Security stage worker %d failed: %s", idx, err)
                            indexed_stage_results[idx] = []

            # Merge and deduplicate on the calling thread in exact original declaration order
            for (stage_name, _), stage_findings in zip(
                stage_jobs, indexed_stage_results, strict=True
            ):
                if not stage_findings:
                    continue
                if stage_name == "semgrep":
                    seen_cwe_keys: set[tuple[str, int, str]] = set()
                    for existing in findings:
                        norm_fp = existing.file_path.replace("\\", "/")
                        for cwe in (existing.cwe_id, *existing.cwe_ids):
                            if cwe and cwe != "CWE-SAST":
                                seen_cwe_keys.add((norm_fp, existing.start_line, cwe.upper()))
                    for sf in stage_findings:
                        norm_fp = sf.file_path.replace("\\", "/")
                        sf_cwes = {
                            c.upper() for c in (sf.cwe_id, *sf.cwe_ids) if c and c != "CWE-SAST"
                        }
                        if sf_cwes and any(
                            (norm_fp, sf.start_line, c) in seen_cwe_keys for c in sf_cwes
                        ):
                            continue
                        for c in sf_cwes:
                            seen_cwe_keys.add((norm_fp, sf.start_line, c))
                        findings.append(sf)
                elif stage_name == "sonar":
                    from vibetrace.quality.adapters.sonar_lint import extract_rspec_short

                    seen_sec_keys = {
                        (f.file_path, f.start_line, extract_rspec_short(f.rule_id))
                        for f in findings
                    }
                    for sf in stage_findings:
                        key = (sf.file_path, sf.start_line, extract_rspec_short(sf.rule_id))
                        if key not in seen_sec_keys:
                            seen_sec_keys.add(key)
                            findings.append(sf)
                else:
                    findings.extend(stage_findings)

        for f in findings:
            CweTaxonomyManager.enrich_finding(f)

        report = SecurityBaselineManager.apply_baseline_to_findings(findings, project_root)
        report.scope_mode = scope_mode
        report.scope_note = scope_note
        return report

    @classmethod
    def record_exception(
        cls,
        project_root: Path,
        finding_id: str,
        rule_id: str,
        file_path: str,
        code_hash: str,
        rationale: str,
        severity: str = "HIGH",
        status: str = "APPROVED",
        reviewed_by: str = "developer",
        category: str = "ast_pattern",
        symbol_name: str | None = None,
        tag: str | None = None,
    ) -> None:
        """Records an approved exception in .vibetrace/security.toml."""
        SecurityBaselineManager.record_exception(
            project_root=project_root,
            finding_id=finding_id,
            rule_id=rule_id,
            file_path=file_path,
            code_hash=code_hash,
            rationale=rationale,
            severity=severity,
            status=status,
            reviewed_by=reviewed_by,
            category=category,
            symbol_name=symbol_name,
            tag=tag,
        )

    @classmethod
    def build_remediation_bundle(
        cls,
        db: IndexerDB,
        project_root: Path,
        finding_id: str | None = None,
        file_filter: str | None = None,
    ) -> dict[str, object]:
        """Generates structured AI remediation instructions and diff guidance for findings."""
        report = cls.audit_project(
            db=db,
            project_root=project_root,
            file_filter=file_filter,
            check_dependencies=finding_id is not None,
            scan_all=file_filter is None,
        )
        targets = [
            f
            for f in report.findings
            if (finding_id and f.id == finding_id) or (not finding_id and f.status != "APPROVED")
        ]
        remediations = []
        for f in targets:
            prompt = (
                f"Remediate {f.cwe_id} ({f.severity}) '{f.title}' in "
                f"{f.file_path}:{f.start_line}-{f.end_line}.\n"
                f"Issue: {f.message}\n"
                f"Guidance: {f.remediation_guidance or ''}\n"
                f"Replace vulnerable code:\n{f.non_compliant_snippet or ''}\n"
                f"With compliant pattern:\n{f.compliant_snippet or ''}"
            )
            taint_slices = f.metadata.get("taint_slices")
            if taint_slices:
                prompt += "\n\nVerified Multi-Hop Taint Lineage:"
                for s in taint_slices:
                    prompt += (
                        f"\n[Hop {s['step']}: {s['symbol']} in "
                        f"{s['file']}:{s['start_line']}-{s['end_line']}]\n{s['snippet']}"
                    )

            remediations.append(
                {
                    "finding_id": f.id,
                    "cwe_id": f.cwe_id,
                    "severity": f.severity,
                    "file_path": f.file_path,
                    "start_line": f.start_line,
                    "end_line": f.end_line,
                    "symbol_name": f.symbol_name,
                    "non_compliant_snippet": f.non_compliant_snippet,
                    "compliant_snippet": f.compliant_snippet,
                    "taint_slices": taint_slices,
                    "ai_fix_prompt": prompt.strip(),
                }
            )
        return {"total_remediations": len(remediations), "remediations": remediations}
