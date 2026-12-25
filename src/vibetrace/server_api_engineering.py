"""REST API endpoints for transitive dependencies, auto-patching, PR taint, and dead code."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, field_validator

from vibetrace.config import resolve_project_root
from vibetrace.indexer.db import IndexerDB
from vibetrace.security.auto_patcher import DependencyAutoPatcher
from vibetrace.security.dep_graph import (
    DependencyGraphBuilder,
    normalize_package_name,
)
from vibetrace.security.pr_bot import PRTaintBot, validate_git_ref
from vibetrace.security.service import SecurityService
from vibetrace.services.diagnose_service import DiagnoseService


def _get_project_root() -> Path:
    return resolve_project_root()


class PatchDepsRequest(BaseModel):
    package: str | None = None
    apply: bool = False
    suppress_unpatched: bool = False


class PRTaintApplyRequest(BaseModel):
    base_ref: str = "main"
    staged: bool = False
    pr_number: int | None = None

    @field_validator("base_ref")
    @classmethod
    def _validate_base_ref(cls, value: str) -> str:
        return validate_git_ref(value)


def get_engineering_router(get_db: Callable[[], IndexerDB]) -> APIRouter:
    router = APIRouter(tags=["engineering"])

    @router.get("/api/deps/why")
    def get_deps_why(package: str = Query(..., min_length=1)) -> dict[str, Any]:
        """Explain root causation chains that introduce a transitive dependency."""
        root = _get_project_root()
        graph = DependencyGraphBuilder.build(root)
        norm_target = normalize_package_name(package)
        chains = graph.resolve_why(norm_target)
        return {
            "target": package,
            "normalized": norm_target,
            "found": len(chains) > 0,
            "chains_count": len(chains),
            "chains": [c.model_dump() for c in chains],
        }

    @router.get("/api/deps/tree")
    def get_deps_tree(
        package: str | None = Query(default=None),
        max_depth: int = Query(default=3, ge=1, le=10),
    ) -> dict[str, Any]:
        """Render the lockfile dependency tree from root manifests down to leaves."""
        root = _get_project_root()
        graph = DependencyGraphBuilder.build(root)
        ascii_tree = graph.render_tree(root_package=package, max_depth=max_depth)
        return {
            "root_package": package,
            "max_depth": max_depth,
            "tree": ascii_tree,
        }

    @router.get("/api/deps/conflicts")
    def get_deps_conflicts() -> dict[str, Any]:
        """Detect diamond dependency conflicts across lockfile versions."""
        root = _get_project_root()
        graph = DependencyGraphBuilder.build(root)
        conflicts = graph.detect_conflicts()
        return {
            "total_conflicts": len(conflicts),
            "conflicts": [c.model_dump() for c in conflicts],
        }

    @router.post("/api/security/patch-deps")
    def post_patch_deps(body: PatchDepsRequest) -> dict[str, Any]:
        """Build and optionally apply dependency vulnerability patch plan."""
        root = _get_project_root()
        db = get_db()
        report_sec = SecurityService.audit_project(
            db=db,
            project_root=root,
            check_dependencies=True,
        )
        patch_plan = DependencyAutoPatcher.build_patch_plan(
            project_root=root,
            findings=report_sec.findings,
            db=db,
            package_filter=body.package,
        )
        if body.apply or body.suppress_unpatched:
            patch_plan = DependencyAutoPatcher.apply_patch_plan(
                project_root=root,
                report=patch_plan,
                suppress_unpatched=body.suppress_unpatched,
            )
        return patch_plan.to_dict()

    @router.get("/api/security/pr-taint")
    def get_pr_taint(
        base_ref: str = Query(default="main"),
        staged: bool = Query(default=False),
        pr_number: int | None = Query(default=None),
    ) -> dict[str, Any]:
        """Generate read-only PR-scoped taint review report with inline suggestions."""
        try:
            validate_git_ref(base_ref)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        root = _get_project_root()
        db = get_db()
        try:
            report = PRTaintBot.analyze_pr_diff(
                project_root=root,
                db=db,
                base_ref=base_ref,
                staged=staged,
                pr_number=pr_number,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return report.model_dump()

    @router.post("/api/security/pr-taint/apply")
    def post_pr_taint_apply(body: PRTaintApplyRequest) -> dict[str, Any]:
        """Analyze PR diff for taint findings and apply automated remediations."""
        root = _get_project_root()
        db = get_db()
        try:
            report = PRTaintBot.analyze_pr_diff(
                project_root=root,
                db=db,
                base_ref=body.base_ref,
                staged=body.staged,
                pr_number=body.pr_number,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if report.comments:
            PRTaintBot.apply_remediations(root, report)
        return report.model_dump()

    @router.get("/api/diagnose")
    def get_diagnose_symbol(
        symbol: str = Query(..., min_length=1),
        depth: int = Query(default=2, ge=1, le=5),
        include_code: bool = Query(default=True),
    ) -> dict[str, Any]:
        """Consolidated 360° symbol diagnosis (slice, callers, blast radius, specs, tests)."""
        root = _get_project_root()
        db = get_db()
        report = DiagnoseService.diagnose_symbol(
            db=db,
            project_root=root,
            symbol_name=symbol,
            max_depth=depth,
            include_code=include_code,
        )
        if not report.found:
            raise HTTPException(status_code=404, detail=report.safety_advisory)
        return report.model_dump()

    @router.get("/api/dead-code")
    def get_dead_code(
        limit: int = Query(default=100, ge=1, le=500),
        include_tests: bool = Query(default=False),
        exclude_exported: bool | None = Query(default=None),
    ) -> dict[str, Any]:
        """List unreferenced functions, methods, and classes in the indexed codebase."""
        from vibetrace.config import load_config
        from vibetrace.services.graph_service import find_dead_symbols

        root = _get_project_root()
        db = get_db()
        cfg = load_config(root)
        exclude_exp = (
            cfg.deadcode.exclude_exported if exclude_exported is None else exclude_exported
        )
        results = find_dead_symbols(
            db=db,
            limit=limit,
            include_tests=include_tests,
            ignore_symbols=cfg.deadcode.ignore_symbols,
            exclude_exported=bool(exclude_exp),
        )
        return {"total": len(results), "symbols": results}

    @router.get("/api/report")
    def get_architecture_report(
        top: int = Query(default=10, ge=1, le=50),
    ) -> dict[str, Any]:
        """Return community clustering, god nodes, and cross-community bridges."""
        from vibetrace.services.architecture_report_service import generate_architecture_report

        root = _get_project_root()
        db = get_db()
        report = generate_architecture_report(db=db, root=root, top_n=top)
        return report.model_dump()

    return router
