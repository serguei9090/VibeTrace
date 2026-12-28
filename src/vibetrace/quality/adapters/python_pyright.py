"""Production Pyright Adapter for Python Semantic Type & Coroutine Analysis.

Executes Pyright in subprocess with --outputjson, extracts type errors,
unawaited coroutines, and type mismatches, mapping them to Sonar QualityFinding specs.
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

logger = logging.getLogger(__name__)

BUNDLED_PRESET_PATH = (
    Path(__file__).parent.parent.parent / "resources" / "presets" / "pyright_sonar.json"
)


class PyrightAdapter(LinterSubEngine):
    """Sub-engine adapter executing Pyright in subprocess and extracting type diagnostics."""

    name = "pyright"

    def __init__(self, timeout_sec: float = 25.0, *, allow_local_tools: bool = False) -> None:
        self.timeout_sec = timeout_sec
        self.allow_local_tools = allow_local_tools
        self._cached_runner: list[str] | None = None

    def _resolve_config_path(self, project_root: Path) -> Path:
        """Prefers local .vibetrace/config/pyright.json if present, or bundled preset."""
        override = project_root / ".vibetrace" / "config" / "pyright.json"
        if override.is_file():
            return override
        return BUNDLED_PRESET_PATH

    def _find_runner(self, project_root: Path) -> list[str] | None:
        """Determines the best working executable runner for Pyright in the workspace."""

        def _probe(trusted: bool) -> list[str] | None:
            candidates: list[list[str]] = []
            is_win = os.name == "nt"
            venv_bin = "Scripts" if is_win else "bin"
            cmd_suffix = ".cmd" if is_win else ""
            exe_suffix = ".exe" if is_win else ""

            if trusted:
                venv_pyright = resolve_binary(
                    project_root / ".venv" / venv_bin / f"pyright{cmd_suffix}",
                    project_root,
                    allow_local_tools=True,
                )
                if venv_pyright:
                    candidates.append([venv_pyright])

            for suffix in (exe_suffix, cmd_suffix):
                active_pyright = resolve_binary(
                    Path(sys.executable).parent / f"pyright{suffix}",
                    project_root,
                    allow_local_tools=trusted,
                )
                if active_pyright and [active_pyright] not in candidates:
                    candidates.append([active_pyright])

            which_pyright = resolve_binary("pyright", project_root, allow_local_tools=trusted)
            if which_pyright and [which_pyright] not in candidates:
                candidates.append([which_pyright])

            which_uv = resolve_binary("uv", project_root, allow_local_tools=trusted)
            if trusted and (project_root / ".venv").is_dir() and which_uv:
                candidates.append([which_uv, "run", "--no-sync", "pyright"])

            which_uvx = resolve_binary("uvx", project_root, allow_local_tools=trusted)
            if which_uvx:
                candidates.append([which_uvx, "pyright"])
            elif which_uv:
                candidates.append([which_uv, "tool", "run", "pyright"])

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
        """Verifies if Pyright can be executed."""
        return self._find_runner(project_root) is not None

    def _run_pyright(self, args: list[str], project_root: Path) -> list[dict[str, Any]]:
        """Executes Pyright with JSON output formatting and returns parsed diagnostics."""
        runner = self._find_runner(project_root)
        if not runner:
            return []

        config_path = self._resolve_config_path(project_root)
        safe_args = sanitize_cli_path_args(args, with_separator=False)
        cmd = [*runner, "--project", str(config_path), "--outputjson", *safe_args]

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
            diagnostics = parsed.get("generalDiagnostics")
            return diagnostics if isinstance(diagnostics, list) else []
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as err:
            logger.debug("Pyright execution encountered: %s", err)
            return []

    def _map_item_to_finding(
        self,
        item: dict[str, Any],
        project_root: Path,
    ) -> QualityFinding | None:
        """Translates a raw Pyright JSON diagnostic item into a QualityFinding."""
        file_path_str = str(item.get("file") or "")
        rel_path = normalize_finding_path(file_path_str, project_root)

        # Skip vendor directories
        if "/.venv/" in f"/{rel_path}/" or "/node_modules/" in f"/{rel_path}/":
            return None

        range_info = item.get("range") or {}
        start_pt = range_info.get("start") or {}
        end_pt = range_info.get("end") or start_pt
        start_line = int(start_pt.get("line") or 0) + 1
        end_line = int(end_pt.get("line") or start_line - 1) + 1
        message = str(item.get("message") or "")
        pyright_rule = str(item.get("rule") or "reportGeneralTypeIssues")
        severity_str = str(item.get("severity") or "warning").lower()

        # Categorize rule into Sonar-equivalent concepts
        lower_msg = message.lower()
        if "was never awaited" in lower_msg or "coroutine" in lower_msg:
            rule_id = "python:S6544"
            rspec_id = "RSPEC-6544"
            category = QualityCategory.RELIABILITY
            severity = QualitySeverity.HIGH
            title = "Coroutines and Promises must be awaited or handled."
        elif "is deprecated" in lower_msg:
            rule_id = "python:S1874"
            rspec_id = "RSPEC-1874"
            category = QualityCategory.MAINTAINABILITY
            severity = QualitySeverity.MEDIUM
            title = "Deprecated API or symbol usage should be replaced."
        else:
            rule_id = f"python:{pyright_rule}"
            rspec_id = f"PYRIGHT-{pyright_rule}"
            category = (
                QualityCategory.RELIABILITY
                if severity_str == "error"
                else QualityCategory.CODE_SMELL
            )
            severity = QualitySeverity.HIGH if severity_str == "error" else QualitySeverity.MEDIUM
            title = f"Type Check: {message.splitlines()[0][:80]}"

        raw_id = f"{rel_path}:{start_line}:{rule_id}:{message}"
        fid = f"QUAL-TYPE-{hashlib.sha256(raw_id.encode('utf-8')).hexdigest()[:12]}"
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
            compliant_snippet=None,
            remediation_guidance="Resolve type conflict or annotate with specific type.",
            cwe_ids=[],
            owasp_category=None,
        )

    def audit_file(self, file_path: Path, project_root: Path) -> list[QualityFinding]:
        """Audits a single Python file for semantic type issues."""
        if file_path.suffix.lower() != ".py":
            return []
        items = self._run_pyright([sanitize_cli_path_arg(file_path)], project_root)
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
        """Audits target files or entire project root for type errors."""
        args: list[str] = []
        if file_list is not None:
            py_files = [sanitize_cli_path_arg(p) for p in file_list if p.suffix.lower() == ".py"]
            if not py_files:
                return []
            args = py_files

        items = self._run_pyright(args, project_root)
        findings: list[QualityFinding] = []
        for item in items:
            f = self._map_item_to_finding(item, project_root)
            if f:
                findings.append(f)
        return findings
