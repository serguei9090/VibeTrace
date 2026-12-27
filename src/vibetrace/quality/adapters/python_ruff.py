"""Production Ruff Adapter for Python Quality & Clean Code Analysis.

Executes Ruff with isolated VibeTrace Sonar-grade presets, maps raw Ruff codes
(B006, SIM102, E722) to canonical Sonar RSPEC IDs, and emits structured QualityFindings.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from vibetrace.quality.adapters.base import (
    LinterSubEngine,
    cached_tool_probe,
    normalize_finding_path,
    resolve_binary,
    sanitize_cli_path_arg,
    sanitize_cli_path_args,
)
from vibetrace.quality.models import QualityCategory, QualityFinding, QualitySeverity
from vibetrace.quality.rules import QUALITY_RULES_CATALOG, get_rule_spec, resolve_canonical_rule_id

logger = logging.getLogger(__name__)

BUNDLED_PRESET_PATH = (
    Path(__file__).parent.parent.parent / "resources" / "presets" / "ruff_sonar.toml"
)


class RuffAdapter(LinterSubEngine):
    """Sub-engine adapter executing Ruff in subprocess and normalizing findings to Sonar RSPEC."""

    name = "ruff"

    def __init__(self, timeout_sec: float = 15.0, *, allow_local_tools: bool = False) -> None:
        self.timeout_sec = timeout_sec
        self.allow_local_tools = allow_local_tools
        self._cached_runner: list[str] | None = None

    def _resolve_config_path(self, project_root: Path) -> Path:
        """Resolves configuration based on user settings in .vibetrace.toml."""
        from vibetrace.config import resolve_linter_mode

        mode = resolve_linter_mode(project_root, "ruff")
        if mode == "project":
            for cand in ("ruff.toml", ".ruff.toml", "pyproject.toml"):
                p = project_root / cand
                if p.is_file():
                    return p

        override = project_root / ".vibetrace" / "config" / "ruff.toml"
        if override.is_file():
            return override
        return BUNDLED_PRESET_PATH

    def _find_runner(self, project_root: Path) -> list[str] | None:
        """Determines the best working executable runner for Ruff in the workspace."""

        def _probe(trusted: bool) -> list[str] | None:
            candidates: list[list[str]] = []
            is_win = os.name == "nt"
            venv_bin = "Scripts" if is_win else "bin"
            exe_suffix = ".exe" if is_win else ""

            if trusted:
                venv_ruff = resolve_binary(
                    project_root / ".venv" / venv_bin / f"ruff{exe_suffix}",
                    project_root,
                    allow_local_tools=True,
                )
                if venv_ruff:
                    candidates.append([venv_ruff])

            active_ruff = resolve_binary(
                Path(sys.executable).parent / f"ruff{exe_suffix}",
                project_root,
                allow_local_tools=trusted,
            )
            if active_ruff and [active_ruff] not in candidates:
                candidates.append([active_ruff])

            which_ruff = resolve_binary("ruff", project_root, allow_local_tools=trusted)
            if which_ruff and [which_ruff] not in candidates:
                candidates.append([which_ruff])

            which_uv = resolve_binary("uv", project_root, allow_local_tools=trusted)
            if trusted and (project_root / ".venv").is_dir() and which_uv:
                candidates.append([which_uv, "run", "--no-sync", "ruff"])

            which_uvx = resolve_binary("uvx", project_root, allow_local_tools=trusted)
            if which_uvx:
                candidates.append([which_uvx, "ruff"])
            elif which_uv:
                candidates.append([which_uv, "tool", "run", "ruff"])

            for cand in candidates:
                try:
                    res = subprocess.run(
                        [*cand, "--version"],
                        cwd=str(project_root),
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=5.0,
                    )
                    if res.returncode == 0:
                        return cand
                except (OSError, subprocess.SubprocessError):
                    continue

            return None

        runner = cached_tool_probe(self, project_root, _probe)
        self._cached_runner = runner
        return runner

    def is_available(self, project_root: Path) -> bool:
        """Verifies if Ruff can be executed."""
        return self._find_runner(project_root) is not None

    def _run_ruff(self, args: list[str], project_root: Path) -> list[dict[str, Any]]:
        """Executes Ruff with JSON output formatting and returns parsed diagnostics."""
        runner = self._find_runner(project_root)
        if not runner:
            return []

        config_path = self._resolve_config_path(project_root)
        safe_args = sanitize_cli_path_args(args, with_separator=True)
        cmd = [*runner, "check", "--config", str(config_path), "--output-format=json", *safe_args]

        try:
            res = subprocess.run(
                cmd,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_sec,
            )
            if not res.stdout.strip():
                return []
            parsed = json.loads(res.stdout)
            return parsed if isinstance(parsed, list) else []
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as err:
            logger.debug("Ruff execution encountered: %s", err)
            return []

    def _map_item_to_finding(
        self,
        item: dict[str, Any],
        project_root: Path,
    ) -> QualityFinding | None:
        """Translates a raw Ruff JSON diagnostic item into a Sonar-mapped QualityFinding."""
        code = str(item.get("code") or "").strip()
        file_path_str = str(item.get("filename") or "")
        rel_path = normalize_finding_path(file_path_str, project_root)

        loc = item.get("location") or {}
        end_loc = item.get("end_location") or loc
        start_line = int(loc.get("row") or 1)
        end_line = int(end_loc.get("row") or start_line)
        message = str(item.get("message") or "")

        # Map Ruff vendor code to canonical Sonar RSPEC rule
        canonical_id = resolve_canonical_rule_id(code)
        spec = get_rule_spec(canonical_id) or QUALITY_RULES_CATALOG.get(code)

        if spec:
            rule_id = f"python:{spec.rule_id}"
            rspec_id = spec.rspec_id
            category = spec.category
            severity = spec.severity
            title = spec.title
            compliant_snippet = spec.compliant_example
            remediation_guidance = spec.explanation
            cwe_ids = list(spec.cwe_ids) if spec.cwe_ids else []
            owasp = spec.owasp
        else:
            rule_id = f"python:{code}"
            rspec_id = f"RUFF-{code}"
            category = QualityCategory.CODE_SMELL
            if code.startswith(("B", "E", "F")):
                severity = QualitySeverity.MEDIUM
            else:
                severity = QualitySeverity.LOW
            title = message
            compliant_snippet = None
            remediation_guidance = (
                f"Consult Ruff rule documentation: https://docs.astral.sh/ruff/rules/{code}"
            )
            cwe_ids = []
            owasp = None

        raw_id = f"{rel_path}:{start_line}:{code}:{message}"
        fid = f"QUAL-{code}-{hashlib.sha256(raw_id.encode('utf-8')).hexdigest()[:12]}"
        code_hash = hashlib.sha256(message.encode("utf-8")).hexdigest()

        return QualityFinding(
            id=fid,
            rule_id=rule_id,
            rspec_id=rspec_id,
            category=category,
            severity=severity,
            title=title,
            message=message,
            file_path=rel_path,
            start_line=start_line,
            end_line=end_line,
            symbol_name=None,
            code_hash=code_hash,
            non_compliant_snippet=None,
            compliant_snippet=compliant_snippet,
            remediation_guidance=remediation_guidance,
            cwe_ids=cwe_ids,
            owasp_category=owasp,
        )

    def audit_file(self, file_path: Path, project_root: Path) -> list[QualityFinding]:
        """Audits a single target Python file."""
        if file_path.suffix.lower() != ".py":
            return []
        items = self._run_ruff([sanitize_cli_path_arg(file_path)], project_root)
        findings: list[QualityFinding] = []
        for item in items:
            f = self._map_item_to_finding(item, project_root)
            if f:
                findings.append(f)
        return findings

    def audit_project(
        self,
        project_root: Path,
        file_list: list[Path] | None = None,
    ) -> list[QualityFinding]:
        """Audits target files or entire project root in batch mode."""
        args: list[str] = []
        if file_list is not None:
            py_files = [sanitize_cli_path_arg(p) for p in file_list if p.suffix.lower() == ".py"]
            if not py_files:
                return []
            args = py_files
        else:
            args = ["."]

        items = self._run_ruff(args, project_root)
        findings: list[QualityFinding] = []
        for item in items:
            f = self._map_item_to_finding(item, project_root)
            if f:
                findings.append(f)
        return findings

    def fix_files(
        self,
        project_root: Path,
        file_list: list[Path] | None = None,
    ) -> dict[str, Any]:
        """Runs ruff check --fix and ruff format on specified files."""
        runner = self._find_runner(project_root)
        if not runner:
            return {"engine": "ruff", "available": False, "success": False, "files_count": 0}

        config_path = self._resolve_config_path(project_root)
        if file_list is not None:
            targets = [sanitize_cli_path_arg(p) for p in file_list if p.suffix.lower() == ".py"]
            if not targets:
                return {"engine": "ruff", "available": True, "success": True, "files_count": 0}
        else:
            targets = ["."]

        safe_targets = sanitize_cli_path_args(targets, with_separator=True)
        cmd_fix = [*runner, "check", "--fix", "--config", str(config_path), *safe_targets]
        cmd_fmt = [*runner, "format", "--config", str(config_path), *safe_targets]

        try:
            res_fix = subprocess.run(
                cmd_fix,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_sec * 2,
            )
            res_fmt = subprocess.run(
                cmd_fmt,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_sec * 2,
            )
            return {
                "engine": "ruff",
                "available": True,
                "success": res_fix.returncode in (0, 1) and res_fmt.returncode == 0,
                "files_count": len(targets) if targets != ["."] else 0,
                "output": f"{res_fix.stdout}\n{res_fmt.stdout}".strip(),
            }
        except (OSError, subprocess.SubprocessError) as err:
            logger.debug("Ruff fix execution error: %s", err)
            return {"engine": "ruff", "available": True, "success": False, "error": str(err)}
