"""Configuration engine for VibeTrace.

Manages project-level settings loaded from `.vibetrace.toml` at the project root
(or `vibetrace_context/config.toml` fallback), providing typed contracts for
databases, vector backends, and indexing behavior.
"""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def normalize_embedding_device(device: str | None) -> str:
    """Validate and normalize the vector compute device ('gpu' default, or 'cpu')."""
    raw = (device if device is not None else "gpu").strip().lower()
    if raw in ("", "gpu", "cuda", "directml", "dml"):
        return "gpu"
    if raw == "cpu":
        return "cpu"
    raise ValueError(
        f"Invalid compute device '{device}'. Allowed values: 'gpu' (default) or 'cpu'."
    )


def clamp_audit_workers(value: Any) -> int:
    """Coerce and clamp audit adapter worker count to the bounded range [1, 8]."""
    if value is None:
        return 4
    if isinstance(value, bool):
        raise ValueError("max_workers must be an integer between 1 and 8")
    return max(1, min(8, int(value)))


class ProjectConfig(BaseModel):
    """Metadata identifying the project workspace."""

    name: str = Field(
        default="project",
        description="Project identifier (tenant partition key in central DB)",
    )


class DatabaseConfig(BaseModel):
    """Relational and AST graph database configuration."""

    backend: str = Field(
        default="sqlite",
        description="Storage backend: 'sqlite' (default/embedded). Future enterprise: 'postgres'",
    )
    path: str = Field(
        default=".vibetrace/vibetrace.db",
        description="Path to SQLite database file (relative to project root)",
    )
    busy_timeout_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=300.0,
        description="Busy timeout in seconds for SQLite multi-process write contention",
    )


class VectorConfig(BaseModel):
    """Vector database and embedding model configuration."""

    codebase: bool = Field(
        default=False,
        description="Whether to automatically compute embeddings for codebase symbols",
    )
    device: str = Field(
        default="gpu",
        description="Target compute device: 'gpu' (default, DirectML) or 'cpu'",
    )

    @field_validator("device", mode="before")
    @classmethod
    def _validate_device(cls, value: str | None) -> str:
        return normalize_embedding_device(value)

    engine: str = Field(
        default="lancedb",
        description="Vector engine: 'lancedb' (embedded/cloud) or 'none'",
    )
    uri: str = Field(
        default=".vibetrace/vectors.lance",
        description="Path or URI for vector storage (local directory or 's3://bucket/path')",
    )
    model_id: str = Field(
        default="google/embeddinggemma-2",
        description="HuggingFace model identifier for symbol embeddings",
    )
    dimensions: int = Field(
        default=256,
        ge=64,
        le=768,
        description="Target Matryoshka vector dimension",
    )
    batch_size: int = Field(
        default=32,
        ge=1,
        le=512,
        description="Batch size for vector encoding",
    )


class IndexerConfig(BaseModel):
    """AST indexer and repository synchronization configuration."""

    debounce_seconds: float = Field(
        default=2.0,
        ge=0.0,
        le=60.0,
        description="Debounce window in seconds for Git-SHA delta sync checks (<20ms)",
    )
    auto_sync: bool = Field(
        default=True,
        description="Automatically synchronize working tree changes during queries",
    )
    lsp_mode: str = Field(
        default="auto",
        description="LSP resolution mode: 'auto' (detect/use LSP), 'always', or 'off'",
    )
    exclude_patterns: list[str] = Field(
        default_factory=lambda: [
            "CodeIngestTest/**",
            "scratch/**",
            "tests/fixtures/**",
            "**/*.min.js",
            "**/*.bundle.js",
        ],
        description="Glob or gitignore patterns to exclude from AST indexing and graph analysis",
    )


class LinterConfigs(BaseModel):
    """Engine configuration selection: 'project' (root config), 'strict' (preset), or 'auto'."""

    ruff: str = Field(default="auto", description="'project' | 'strict' | 'auto'")
    biome: str = Field(default="auto", description="'project' | 'strict' | 'auto'")
    typescript: str = Field(default="auto", description="'project' | 'strict' | 'auto'")
    golang: str = Field(default="auto", description="'project' | 'strict' | 'auto'")
    rust: str = Field(default="auto", description="'project' | 'strict' | 'auto'")
    php: str = Field(default="auto", description="'project' | 'strict' | 'auto'")


class QualityConfig(BaseModel):
    """Quality rules synchronization and custom Sonar/remote feed configuration."""

    include_tests: bool = Field(
        default=False,
        description="Whether to include test files (*test*, tests/**) in quality/security gates",
    )
    exclude_patterns: list[str] = Field(
        default_factory=lambda: [
            "tests/**",
            "test/**",
            "__tests__/**",
            "e2e/**",
            "fixtures/**",
            "**/test_*",
            "**/*_test.*",
            "**/*.spec.*",
            "**/*.test.*",
            "**/conftest.py",
            "src/vibetrace/resources/*.json",
            "rules/*.json",
        ],
        description="Glob patterns excluded from audits unless include_tests=true",
    )
    sonar_url: str = Field(
        default="http://localhost:9000",
        description="SonarQube Server URL for syncing or importing custom quality profiles",
    )
    sonar_token: str | None = Field(
        default=None,
        description="SonarQube authentication token (e.g. 'squ_...')",
    )
    enable_sonar: bool = Field(
        default=False,
        description="Enable optional Tier-2 SonarLint headless Java engine during audits",
    )
    linter_configs: LinterConfigs = Field(
        default_factory=LinterConfigs,
        description="Sub-engine configuration resolution preferences ('project' | 'strict')",
    )
    max_workers: int = Field(
        default=4,
        ge=1,
        le=8,
        description="Maximum concurrent external quality adapters (clamped between 1 and 8)",
    )

    @field_validator("max_workers", mode="before")
    @classmethod
    def _clamp_max_workers(cls, value: Any) -> int:
        return clamp_audit_workers(value)


class SecurityConfig(BaseModel):
    """Configuration contract for security auditing and external SAST/Container adapters."""

    enable_taint: bool = Field(
        default=True,
        description="Enable AST reachability and taint analysis from untrusted entry points",
    )
    check_dependencies: bool = Field(
        default=True,
        description="Check dependency lockfiles for known CVEs via Google OSV",
    )
    enable_semgrep: bool = Field(
        default=True,
        description="Auto-run Semgrep deep SAST scan when available in PATH",
    )
    enable_trivy: bool = Field(
        default=True,
        description="Auto-run Trivy container/IaC scanner when Dockerfiles or K8s manifests exist",
    )
    max_workers: int = Field(
        default=4,
        ge=1,
        le=8,
        description="Maximum concurrent external security adapters (clamped between 1 and 8)",
    )

    @field_validator("max_workers", mode="before")
    @classmethod
    def _clamp_max_workers(cls, value: Any) -> int:
        return clamp_audit_workers(value)


class DeadCodeConfig(BaseModel):
    """Dead-code analysis exclusions and visibility settings."""

    ignore_symbols: list[str] = Field(
        default_factory=list,
        description="Symbol names or qualified names to ignore in dead-code reports",
    )
    exclude_exported: bool = Field(
        default=False,
        description="Exclude exported/public API symbols from dead-code reports",
    )


class SplitsConfig(BaseModel):
    """Architectural split and file-size monolith audit configuration."""

    max_lines: int = Field(
        default=600,
        ge=50,
        le=10000,
        description="Target maximum lines per file before recommending a split",
    )
    margin: int = Field(
        default=100,
        ge=0,
        le=5000,
        description="Buffer margin lines above max_lines (hard ceiling = max_lines + margin)",
    )
    approved_files: list[str] = Field(
        default_factory=list,
        description="File paths approved to exceed max_lines / ceiling",
    )


class DocsConfig(BaseModel):
    """Documentation catalogs and multilingual locale ranking preferences."""

    preferred_locale: str = Field(
        default="en",
        description="Preferred ISO locale code for multilingual docs auto-detection and ranking",
    )
    catalogs: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Named documentation catalogs mapping to local paths or globs",
    )


class LspServerConfig(BaseModel):
    """Per-language LSP resolution configuration."""

    mode: Literal["local", "global"] = Field(
        default="global",
        description=(
            "'global' (default): resolve from system PATH and trusted user tool directories "
            "(outside project root); "
            "'local': resolve in project .vibetrace/bin, .vibetrace/tools, .venv, or "
            "node_modules/.bin (requires explicit repository trust)"
        ),
    )
    path: str = Field(
        default="",
        description=(
            "Optional explicit LSP binary path when mode = 'global' "
            "(honored only for trusted repositories; empty = PATH)"
        ),
    )


class LspConfig(BaseModel):
    """Project-local and hybrid per-language LSP resolution settings."""

    bin_dir: str = Field(
        default=".vibetrace/bin",
        description="Project-relative directory for local pinned LSP binaries",
    )
    servers: dict[str, LspServerConfig] = Field(
        default_factory=dict,
        description="Per-language LSP mode/path overrides (keyed by canonical language name)",
    )


class VibeTraceConfig(BaseModel):
    """Unified configuration contract for VibeTrace."""

    project: ProjectConfig = Field(default_factory=ProjectConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    vectors: VectorConfig = Field(default_factory=VectorConfig)
    docs: DocsConfig = Field(default_factory=DocsConfig)
    lsp: LspConfig = Field(default_factory=LspConfig)
    deadcode: DeadCodeConfig = Field(default_factory=DeadCodeConfig)
    splits: SplitsConfig = Field(default_factory=SplitsConfig)
    indexer: IndexerConfig = Field(default_factory=IndexerConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)


def resolve_project_root(fallback: Path | str | None = None) -> Path:
    """Resolve the active project root from VIBETRACE_PROJECT_ROOT or fallback/CWD."""
    env_root = os.environ.get("VIBETRACE_PROJECT_ROOT")
    if env_root and Path(env_root).is_dir():
        return Path(env_root).resolve()
    if fallback is not None:
        return Path(fallback).resolve()
    return Path.cwd().resolve()


def get_trust_store_path() -> Path:
    """Return the user-level workspace trust store path outside any repository."""
    return Path.home() / ".vibetrace" / "trusted_repos.json"


def _load_trusted_roots() -> list[str]:
    """Load canonical trusted repository root paths from the user-level trust store."""
    store = get_trust_store_path()
    if not store.is_file():
        return []
    try:
        raw = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return []
    if isinstance(raw, dict):
        entries = raw.get("trusted_roots", [])
    elif isinstance(raw, list):
        entries = raw
    else:
        return []
    return [item for item in entries if isinstance(item, str) and item.strip()]


def is_repo_trusted(project_root: Path | None, *, trust_repo: bool = False) -> bool:
    """Return True if the repository is explicitly trusted via flag or user trust store."""
    if trust_repo:
        return True
    if project_root is None:
        return False
    try:
        canonical_root = project_root.resolve()
    except OSError:
        return False
    for entry in _load_trusted_roots():
        try:
            if Path(entry).resolve() == canonical_root:
                return True
        except OSError:
            continue
    return False


def trust_repo_path(project_root: Path) -> Path:
    """Record a repository root in the user-level trust store outside the repository."""
    canonical = str(project_root.resolve())
    roots = _load_trusted_roots()
    if canonical not in roots:
        roots.append(canonical)
    store = get_trust_store_path()
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps({"trusted_roots": roots}, indent=2) + "\n", encoding="utf-8")
    return store


def untrust_repo_path(project_root: Path) -> bool:
    """Remove a repository root from the user-level trust store if present."""
    canonical = project_root.resolve()
    roots = _load_trusted_roots()
    remaining: list[str] = []
    removed = False
    for entry in roots:
        try:
            if Path(entry).resolve() == canonical:
                removed = True
                continue
        except OSError:
            pass
        remaining.append(entry)
    if removed:
        store = get_trust_store_path()
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(
            json.dumps({"trusted_roots": remaining}, indent=2) + "\n", encoding="utf-8"
        )
    return removed


def get_config_path(project_root: Path) -> Path | None:
    """Locate the configuration file using hierarchical discovery."""
    candidates = [
        project_root / ".vibetrace.toml",
        project_root / "vibetrace.toml",
        project_root / "vibetrace_context" / "config.toml",
        project_root / ".vibetrace" / "config.toml",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


_SYSTEM_TOOLCHAIN_LSP_LANGUAGES = frozenset({"rust", "c", "cpp", "java"})


def _render_lsp_toml_section(detected_languages: list[str] | None = None) -> str:
    """Render documented [lsp] and detected [lsp.servers.<lang>] configuration blocks."""
    lines = [
        "[lsp]",
        '# Project-local directory for pinned LSP binaries (default: ".vibetrace/bin")',
        "# Modes per language:",
        '#   "local"  -> strictly resolve inside <project>/.vibetrace/bin or .vibetrace/tools',
        '#   "global" -> resolve from PATH (when path = "") or explicit executable path',
        'bin_dir = ".vibetrace/bin"',
    ]
    seen: set[str] = set()
    for lang in detected_languages or []:
        norm = lang.strip().lower()
        if not norm or norm in seen:
            continue
        seen.add(norm)
        lines.append("")
        if norm in _SYSTEM_TOOLCHAIN_LSP_LANGUAGES:
            lines.append(
                f'# System toolchain LSP ({norm}); path = "" uses PATH or set explicit binary'
            )
            mode = "global"
        else:
            mode = "local"
        lines.extend([f"[lsp.servers.{norm}]", f'mode = "{mode}"', 'path = ""'])
    if not seen:
        lines.extend(
            [
                "",
                "# Per-language overrides example:",
                "# [lsp.servers.python]",
                '# mode = "global" # or "local" (default)',
                '# path = ""       # empty uses PATH, or set explicit path to binary',
            ]
        )
    return "\n".join(lines)


def generate_default_config_toml(
    project_name: str = "project",
    include_tests: bool = False,
    codebase_embeddings: bool = False,
    compute_device: str = "gpu",
    enable_sonar: bool = False,
    enable_semgrep: bool = True,
    enable_trivy: bool = True,
    lsp_mode: str = "auto",
    detected_languages: list[str] | None = None,
) -> str:
    """Generate documented default TOML configuration."""
    # Sanitize project name against invalid characters / multiline injections
    sanitized_name = (
        "".join(c for c in project_name if c.isalnum() or c in ("-", "_", ".", " ")).strip()
        or "project"
    )
    safe_name = sanitized_name.replace('"', '\\"')
    inc_str = "true" if include_tests else "false"
    emb_str = "true" if codebase_embeddings else "false"
    sonar_str = "true" if enable_sonar else "false"
    semgrep_str = "true" if enable_semgrep else "false"
    trivy_str = "true" if enable_trivy else "false"
    dev_str = normalize_embedding_device(compute_device)
    return f"""# VibeTrace Configuration Contract
# Resides at project root for easy discovery and team version-control.

[project]
# Project identifier (used as partition discriminator key for central databases)
name = "{safe_name}"

[database]
# Storage backend: "sqlite" (default). Future enterprise: "postgres"
backend = "sqlite"
# Local path for SQLite (stored safely inside .vibetrace/)
path = ".vibetrace/vibetrace.db"
# Connection busy timeout in seconds
busy_timeout_seconds = 30.0

[vectors]
# Automatically compute embeddings for codebase symbols (default: false)
codebase = {emb_str}
# Target compute device: "gpu" (default, DirectML) or "cpu"
device = "{dev_str}"
# Vector engine: "lancedb" (recommended) or "none"
engine = "lancedb"
# Local directory or remote cloud URI (e.g. "s3://company-vectors/{safe_name}")
uri = ".vibetrace/vectors.lance"
# Embedding model and Matryoshka dimension
model_id = "google/embeddinggemma-2"
dimensions = 256
batch_size = 32

[indexer]
# Working-tree Git-SHA delta debounce window (<20ms check)
debounce_seconds = 2.0
# Auto-sync working tree changes during queries
auto_sync = true
# LSP dynamic call resolution mode: "auto" (bridge missing dynamic types), "always", or "off"
lsp_mode = "{lsp_mode}"
# Folders and glob patterns excluded from indexing
exclude_patterns = [
    "CodeIngestTest/**",
    "scratch/**",
    "tests/fixtures/**",
    "**/*.min.js",
]

[splits]
# Target maximum lines per file and acceptable buffer margin (ceiling = max_lines + margin)
max_lines = 600
margin = 100
approved_files = []

# [docs.catalogs]
# "core" = ["docs"]

[quality]
# Include test files (*test*, tests/**, *.spec.*) in Quality & Security audits
include_tests = {inc_str}
# Enable optional Tier-2 SonarLint headless Java engine during audits
enable_sonar = {sonar_str}
# Glob patterns excluded from Quality & Security gates
exclude_patterns = [
    "tests/**",
    "test/**",
    "__tests__/**",
    "e2e/**",
    "fixtures/**",
    "**/test_*",
    "**/*_test.*",
    "**/*.spec.*",
    "**/*.test.*",
    "**/conftest.py",
]
# SonarQube Server URL & Auth token (optional, for custom company rule syncing)
# sonar_url = "http://localhost:9000"
# sonar_token = "squ_..."

[security]
# Deep AST reachability and taint analysis from entry points
enable_taint = true
# Dependency lockfile CVE vulnerability checks via Google OSV
check_dependencies = true
# Automatically run Semgrep SAST rules when available in PATH
enable_semgrep = {semgrep_str}
# Automatically run Trivy container & IaC audits when Dockerfiles/K8s manifests exist
enable_trivy = {trivy_str}

[docs]
# Preferred ISO locale code for multilingual docs auto-detection and RRF boosting
preferred_locale = "en"

{_render_lsp_toml_section(detected_languages)}
"""


def load_config(project_root: Path | str | None = None) -> VibeTraceConfig:
    """Load VibeTrace configuration from project root or return defaults."""
    if project_root is None:
        env_root = os.environ.get("VIBETRACE_PROJECT_ROOT")
        root = Path(env_root).resolve() if env_root else Path.cwd().resolve()
    else:
        root = Path(project_root).resolve()

    if root.is_file():
        root = root.parent

    cfg_file = get_config_path(root)
    if not cfg_file or not cfg_file.exists():
        return VibeTraceConfig(project=ProjectConfig(name=root.name))

    raw_data: dict[str, Any] = {}
    try:
        with cfg_file.open("rb") as f:
            raw_data = tomllib.load(f)
    except tomllib.TOMLDecodeError as err:
        import sys

        warn_msg = f"Warning: Syntax error in {cfg_file}: {err}. Falling back to default config."
        print(warn_msg, file=sys.stderr)
        raw_data = {}
    except OSError as err:
        import sys

        print(f"Warning: Could not read {cfg_file}: {err}. Using default config.", file=sys.stderr)
        raw_data = {}

    cfg = VibeTraceConfig.model_validate(raw_data)
    if not raw_data.get("project", {}).get("name"):
        cfg.project.name = root.name
    return cfg


def save_default_config(
    project_root: Path | str,
    project_name: str | None = None,
    include_tests: bool = False,
    codebase_embeddings: bool = False,
    compute_device: str = "gpu",
    enable_sonar: bool = False,
    enable_semgrep: bool = True,
    enable_trivy: bool = True,
    lsp_mode: str = "auto",
    detected_languages: list[str] | None = None,
    overwrite: bool = False,
) -> Path:
    """Create default .vibetrace.toml at project root if not already present (or if overwrite)."""
    root = Path(project_root).resolve()
    if root.is_file():
        root = root.parent
    target = root / ".vibetrace.toml"
    if overwrite or not target.exists():
        name = project_name or root.name
        content = generate_default_config_toml(
            name,
            include_tests=include_tests,
            codebase_embeddings=codebase_embeddings,
            compute_device=compute_device,
            enable_sonar=enable_sonar,
            enable_semgrep=enable_semgrep,
            enable_trivy=enable_trivy,
            lsp_mode=lsp_mode,
            detected_languages=detected_languages,
        )
        target.write_text(content, encoding="utf-8")
    return target


def _canonical_linter_engine(engine: str) -> str:
    """Normalizes linter alias to canonical LinterConfigs field name."""
    norm = engine.lower().strip()
    alias_map = {
        "tsc": "typescript",
        "typescript": "typescript",
        "golangci-lint": "golang",
        "golang": "golang",
        "go": "golang",
        "clippy": "rust",
        "rust": "rust",
        "phpstan": "php",
        "php": "php",
        "ruff": "ruff",
        "biome": "biome",
    }
    return alias_map.get(norm, norm)


def resolve_linter_mode(
    project_root: Path,
    engine: str,
    preloaded_config: VibeTraceConfig | None = None,
) -> str:
    """Resolves whether an engine should use 'project' config or VibeTrace 'strict' preset."""
    canonical_engine = _canonical_linter_engine(engine)
    cfg = preloaded_config or load_config(project_root)
    val = getattr(cfg.quality.linter_configs, canonical_engine, "auto")
    if val in ("project", "strict"):
        return val

    # In 'auto' mode: check if project-level config file exists
    has_project_cfg = False
    if canonical_engine == "ruff":
        has_project_cfg = any(
            (project_root / f).is_file() for f in ("ruff.toml", ".ruff.toml", "pyproject.toml")
        )
    elif canonical_engine == "biome":
        has_project_cfg = any((project_root / f).is_file() for f in ("biome.json", "biome.jsonc"))
    elif canonical_engine == "typescript":
        has_project_cfg = any(
            (project_root / f).is_file()
            for f in ("tsconfig.json", "src/web/tsconfig.app.json", "src/web/tsconfig.json")
        )
    elif canonical_engine == "golang":
        has_project_cfg = any(
            (project_root / f).is_file()
            for f in (".golangci.yml", ".golangci.yaml", ".golangci.toml", "go.mod")
        )
    elif canonical_engine == "rust":
        has_project_cfg = any(
            (project_root / f).is_file() for f in ("Cargo.toml", "clippy.toml", ".clippy.toml")
        )
    elif canonical_engine == "php":
        has_project_cfg = any(
            (project_root / f).is_file()
            for f in ("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon", "composer.json")
        )

    return "project" if has_project_cfg else "strict"


def save_linter_mode(project_root: Path, engine: str, mode: str) -> None:
    """Persists engine configuration choice into .vibetrace.toml."""
    valid_modes = {"project", "strict", "auto"}
    norm_mode = mode.lower().strip()
    if norm_mode not in valid_modes:
        raise ValueError(f"Invalid linter mode '{mode}'. Allowed: {sorted(valid_modes)}")

    canonical_engine = _canonical_linter_engine(engine)
    cfg_file = get_config_path(project_root) or (project_root / ".vibetrace.toml")
    header_block = "[quality.linter_configs]\n"
    line_to_set = f'{canonical_engine} = "{norm_mode}"\n'

    content = ""
    if cfg_file.is_file():
        content = cfg_file.read_text(encoding="utf-8", errors="replace")

    import re

    pattern = re.compile(rf"^\s*{re.escape(canonical_engine)}\s*=\s*.*$", re.MULTILINE)

    if "[quality.linter_configs]" in content:
        lines = content.splitlines(keepends=True)
        new_lines: list[str] = []
        in_section = False
        replaced = False
        for line in lines:
            s_line = line.strip()
            if s_line.startswith("[") and not s_line.startswith("[quality.linter_configs]"):
                if in_section and not replaced:
                    if new_lines and not new_lines[-1].endswith("\n"):
                        new_lines[-1] += "\n"
                    new_lines.append(line_to_set)
                    replaced = True
                in_section = False
            elif s_line == "[quality.linter_configs]":
                in_section = True
            elif in_section and pattern.match(line):
                line = line_to_set
                replaced = True
            new_lines.append(line)
        if in_section and not replaced:
            if new_lines and not new_lines[-1].endswith("\n"):
                new_lines[-1] += "\n"
            new_lines.append(line_to_set)
        content = "".join(new_lines)
    else:
        content = content.rstrip()
        if content:
            content += "\n\n"
        content += f"{header_block}{line_to_set}"

    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text(content, encoding="utf-8")
