"""Lockfile parsers for extracting dependency packages and versions across ecosystems."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from vibetrace.fs_utils import iter_project_files

_LOCKFILE_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "target",
        "dist",
        "build",
        "__pycache__",
        ".ruff_cache",
        ".pytest_cache",
    }
)


@dataclass(frozen=True)
class DependencyPackage:
    name: str
    version: str
    ecosystem: str  # PyPI | npm | Go | crates.io | Maven
    lockfile_path: str


_LOCKFILE_HASH_CACHE: dict[str, tuple[str, list[DependencyPackage]]] = {}

_MAX_IDENTIFIER_LENGTH = 256

# Strict ASCII allowlist regexes forbidding leading dashes, whitespace, control characters,
# and shell metacharacters across all supported ecosystems.
_PYPI_PKG_RE = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
    r"(?:\[[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
    r"(?:,[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)*\])?",
    re.ASCII,
)
_NPM_PKG_RE = re.compile(
    r"(?:@[A-Za-z0-9][A-Za-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*",
    re.ASCII,
)
_CARGO_PKG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*", re.ASCII)
_GO_PKG_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*",
    re.ASCII,
)
_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*", re.ASCII)


def is_valid_package_name(ecosystem: str, package_name: str) -> bool:
    """Returns True if package_name matches the strict allowlist for the ecosystem."""
    if not isinstance(package_name, str) or not package_name:
        return False
    if len(package_name) > _MAX_IDENTIFIER_LENGTH:
        return False
    eco = ecosystem.lower()
    if eco in ("npm", "javascript", "typescript"):
        pattern = _NPM_PKG_RE
    elif eco in ("cargo", "rust", "crates.io"):
        pattern = _CARGO_PKG_RE
    elif eco in ("go", "golang"):
        pattern = _GO_PKG_RE
    else:
        pattern = _PYPI_PKG_RE
    return pattern.fullmatch(package_name) is not None


def is_valid_version(version: str) -> bool:
    """Returns True if version matches the strict allowlist (no whitespace, flags, or metachars)."""
    if not isinstance(version, str) or not version:
        return False
    if len(version) > _MAX_IDENTIFIER_LENGTH:
        return False
    return _VERSION_RE.fullmatch(version) is not None


class LockfileParser:
    """Detects and parses package lockfiles to extract (name, version, ecosystem)."""

    @classmethod
    def _cached_parse(cls, file_path: Path, fn) -> list[DependencyPackage]:
        try:
            digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
        except OSError:
            return []
        key = str(file_path)
        cached = _LOCKFILE_HASH_CACHE.get(key)
        if cached and cached[0] == digest:
            return cached[1]
        pkgs = fn(file_path)
        if len(_LOCKFILE_HASH_CACHE) >= 64:
            _LOCKFILE_HASH_CACHE.pop(next(iter(_LOCKFILE_HASH_CACHE)))
        _LOCKFILE_HASH_CACHE[key] = (digest, pkgs)
        return pkgs

    @classmethod
    def parse_all_lockfiles(cls, project_root: Path) -> list[DependencyPackage]:
        """Discovers and parses all supported lockfiles in the project repository."""
        uv_paths: list[Path] = []
        poetry_paths: list[Path] = []
        req_paths: list[Path] = []
        bun_paths: list[Path] = []
        npm_paths: list[Path] = []
        cargo_paths: list[Path] = []
        go_paths: list[Path] = []

        for file_path, _ in iter_project_files(project_root, skip_dirs=_LOCKFILE_SKIP_DIRS):
            name = file_path.name
            if name == "uv.lock":
                uv_paths.append(file_path)
            elif name == "poetry.lock":
                poetry_paths.append(file_path)
            elif name.startswith("requirements") and name.endswith(".txt"):
                req_paths.append(file_path)
            elif name == "bun.lock":
                bun_paths.append(file_path)
            elif name == "package-lock.json":
                npm_paths.append(file_path)
            elif name == "Cargo.lock":
                cargo_paths.append(file_path)
            elif name == "go.sum":
                go_paths.append(file_path)

        packages: list[DependencyPackage] = []

        # 1. uv.lock / poetry.lock / requirements*.txt (PyPI)
        for uv_path in (*uv_paths, *poetry_paths):
            packages.extend(
                cls._cached_parse(uv_path, lambda p: cls.parse_uv_lock(p, project_root))
            )

        for req_path in req_paths:
            packages.extend(
                cls._cached_parse(req_path, lambda p: cls.parse_requirements_txt(p, project_root))
            )

        # 2. bun.lock / package-lock.json (npm)
        for bun_path in bun_paths:
            packages.extend(
                cls._cached_parse(bun_path, lambda p: cls.parse_bun_lock(p, project_root))
            )

        for npm_path in npm_paths:
            packages.extend(
                cls._cached_parse(npm_path, lambda p: cls.parse_package_lock_json(p, project_root))
            )

        # 3. Cargo.lock (Cargo)
        for cargo_path in cargo_paths:
            packages.extend(
                cls._cached_parse(cargo_path, lambda p: cls.parse_cargo_lock(p, project_root))
            )

        # 4. go.sum (Go)
        for go_path in go_paths:
            packages.extend(cls._cached_parse(go_path, lambda p: cls.parse_go_sum(p, project_root)))

        return packages

    @classmethod
    def parse_uv_lock(cls, file_path: Path, project_root: Path) -> list[DependencyPackage]:
        """Parses uv.lock and poetry.lock TOML files."""
        try:
            raw = tomllib.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            return []

        rel_path = str(file_path.relative_to(project_root)).replace("\\", "/")
        pkgs: list[DependencyPackage] = []
        for pkg in raw.get("package", []):
            if not isinstance(pkg, dict):
                continue
            name = pkg.get("name")
            version = pkg.get("version")
            if (
                isinstance(name, str)
                and isinstance(version, str)
                and is_valid_package_name("PyPI", name)
                and is_valid_version(version)
            ):
                pkgs.append(
                    DependencyPackage(
                        name=name,
                        version=version,
                        ecosystem="PyPI",
                        lockfile_path=rel_path,
                    )
                )
        return pkgs

    @classmethod
    def parse_requirements_txt(cls, file_path: Path, project_root: Path) -> list[DependencyPackage]:
        """Parses pinned `pkg==version` entries from requirements.txt files."""
        try:
            content = file_path.read_text(encoding="utf-8")
        except OSError:
            return []
        rel_path = str(file_path.relative_to(project_root)).replace("\\", "/")
        pkgs: list[DependencyPackage] = []
        for raw_line in content.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            m = re.match(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
            if m:
                name, version = m.group(1), m.group(2)
                if is_valid_package_name("PyPI", name) and is_valid_version(version):
                    pkgs.append(
                        DependencyPackage(
                            name=name,
                            version=version,
                            ecosystem="PyPI",
                            lockfile_path=rel_path,
                        )
                    )
        return pkgs

    @classmethod
    def parse_bun_lock(cls, file_path: Path, project_root: Path) -> list[DependencyPackage]:
        """Parses modern bun.lock JSON format."""
        try:
            raw = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            return []

        rel_path = str(file_path.relative_to(project_root)).replace("\\", "/")
        pkgs: list[DependencyPackage] = []
        packages_dict = raw.get("packages", {})
        if not isinstance(packages_dict, dict):
            return []
        for _key, details in packages_dict.items():
            if isinstance(details, list) and len(details) > 0:
                spec = details[0]
                if isinstance(spec, str) and "@" in spec:
                    last_at = spec.rfind("@")
                    name = spec[:last_at]
                    version = spec[last_at + 1 :]
                    if (
                        is_valid_package_name("npm", name)
                        and is_valid_version(version)
                        and not version.startswith(("^", "~", "*"))
                    ):
                        pkgs.append(
                            DependencyPackage(
                                name=name,
                                version=version,
                                ecosystem="npm",
                                lockfile_path=rel_path,
                            )
                        )
        return pkgs

    @classmethod
    def parse_package_lock_json(
        cls, file_path: Path, project_root: Path
    ) -> list[DependencyPackage]:
        """Parses standard npm package-lock.json."""
        try:
            raw = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            return []

        rel_path = str(file_path.relative_to(project_root)).replace("\\", "/")
        pkgs: list[DependencyPackage] = []
        packages_dict = raw.get("packages", {})
        if not isinstance(packages_dict, dict):
            return []
        for pkg_key, details in packages_dict.items():
            if not pkg_key or not isinstance(pkg_key, str) or not isinstance(details, dict):
                continue
            name = details.get("name") or pkg_key.split("node_modules/")[-1]
            version = details.get("version")
            if (
                isinstance(name, str)
                and isinstance(version, str)
                and is_valid_package_name("npm", name)
                and is_valid_version(version)
            ):
                pkgs.append(
                    DependencyPackage(
                        name=name,
                        version=version,
                        ecosystem="npm",
                        lockfile_path=rel_path,
                    )
                )
        return pkgs

    @classmethod
    def parse_cargo_lock(cls, file_path: Path, project_root: Path) -> list[DependencyPackage]:
        """Parses Cargo.lock TOML."""
        try:
            raw = tomllib.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            return []

        rel_path = str(file_path.relative_to(project_root)).replace("\\", "/")
        pkgs: list[DependencyPackage] = []
        for pkg in raw.get("package", []):
            if not isinstance(pkg, dict):
                continue
            name = pkg.get("name")
            version = pkg.get("version")
            if (
                isinstance(name, str)
                and isinstance(version, str)
                and is_valid_package_name("crates.io", name)
                and is_valid_version(version)
            ):
                pkgs.append(
                    DependencyPackage(
                        name=name,
                        version=version,
                        ecosystem="crates.io",
                        lockfile_path=rel_path,
                    )
                )
        return pkgs

    @classmethod
    def parse_go_sum(cls, file_path: Path, project_root: Path) -> list[DependencyPackage]:
        """Parses go.sum lines."""
        try:
            content = file_path.read_text(encoding="utf-8")
        except Exception:
            return []

        rel_path = str(file_path.relative_to(project_root)).replace("\\", "/")
        seen: set[tuple[str, str]] = set()
        pkgs: list[DependencyPackage] = []

        for line in content.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                name = parts[0]
                version_raw = parts[1].split("/")[0]
                clean_ver = re.sub(r"^v", "", version_raw)
                if (
                    is_valid_package_name("Go", name)
                    and is_valid_version(clean_ver)
                    and (name, clean_ver) not in seen
                ):
                    seen.add((name, clean_ver))
                    pkgs.append(
                        DependencyPackage(
                            name=name,
                            version=clean_ver,
                            ecosystem="Go",
                            lockfile_path=rel_path,
                        )
                    )
        return pkgs
