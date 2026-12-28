import logging
import os
from bisect import bisect_left
from pathlib import Path

import pathspec

logger = logging.getLogger(__name__)

SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        ".vibetrace",
        "node_modules",
        "__pycache__",
        ".ruff_cache",
        "dist",
        "build",
        "target",
        "vendor",
        "venv",
        "vibetrace_context",
        "vibegraph_context",
    }
)


class ModuleResolver:
    """Resolves language-specific module names to local filesystem paths."""

    SRC_DIRS: tuple[str, ...] = ("src", "lib", "python", "include")
    CPP_EXTENSIONS: tuple[str, ...] = (".cpp", ".cc", ".cxx", ".hpp")
    SUPPORTED_EXTENSIONS = (
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".go",
        ".rs",
        ".java",
        ".c",
        ".h",
        ".cpp",
        ".cc",
        ".cxx",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
    )

    def __init__(
        self,
        project_root: Path,
        ignore_spec: pathspec.PathSpec | None = None,
    ):
        self.project_root = project_root.resolve()
        self.ignore_spec = ignore_spec
        self._module_map: dict[str, str] = {}
        self._path_to_modules: dict[str, list[str]] | None = {}
        self.known_files: set[str] = set()
        self._sorted_known_files: list[str] | None = None
        self._cpp_files: set[str] = set()
        self.go_modules: dict[str, str] = {}
        self.cargo_packages: dict[str, str] = {}
        self._build_map()
        self.go_module: str | None = next(iter(self.go_modules.keys()), None)
        self.cargo_package: str | None = next(iter(self.cargo_packages.keys()), None)

    @property
    def module_map(self) -> dict[str, str]:
        """Return the mapping of module names to relative file paths."""
        return self._module_map

    @module_map.setter
    def module_map(self, value: dict[str, str]) -> None:
        self._module_map = value
        self._path_to_modules = None

    def _ensure_path_to_modules(self) -> dict[str, list[str]]:
        """Return the reverse path-to-modules index, rebuilding lazily if needed."""
        if self._path_to_modules is None:
            rebuilt: dict[str, list[str]] = {}
            for name, path in self._module_map.items():
                rebuilt.setdefault(path, []).append(name)
            self._path_to_modules = rebuilt
        return self._path_to_modules

    @property
    def has_cpp_files(self) -> bool:
        """Return True if the indexed workspace contains any C++ source or header files."""
        return bool(self._cpp_files)

    def _get_sorted_known_files(self) -> list[str]:
        """Return a lazily cached sorted list of known relative file paths."""
        if self._sorted_known_files is None:
            self._sorted_known_files = sorted(self.known_files)
        return self._sorted_known_files

    def _is_dir_ignored(self, dir_name: str, rel_root_str: str) -> bool:
        """Return True if a directory should be pruned during traversal."""
        if dir_name.startswith(".") or dir_name in SKIP_DIRS:
            return True
        if self.ignore_spec is not None:
            rel_dir = f"{rel_root_str}/{dir_name}" if rel_root_str else dir_name
            if self.ignore_spec.match_file(rel_dir) or self.ignore_spec.match_file(f"{rel_dir}/"):
                return True
        return False

    def _parse_go_mod(self, g_path: Path, rel_root_str: str) -> None:
        """Parse module name from a go.mod file and record it in go_modules."""
        try:
            content = g_path.read_text(encoding="utf-8", errors="replace")
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.startswith("module "):
                    parts = stripped.split()
                    if len(parts) >= 2:
                        mod_name = parts[1].strip("\"'")
                        self.go_modules[mod_name] = rel_root_str
                        break
        except Exception as e:
            logger.debug("Failed to parse go.mod at %s: %s", g_path, e)

    def _parse_cargo_toml(self, c_path: Path, rel_root_str: str) -> None:
        """Parse package name from a Cargo.toml file and record it in cargo_packages."""
        try:
            content = c_path.read_text(encoding="utf-8", errors="replace")
            in_package = False
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    in_package = stripped == "[package]"
                elif in_package and stripped.startswith("name"):
                    parts = stripped.split("=", 1)
                    if len(parts) == 2:
                        pkg_name = parts[1].strip(" \"'")
                        self.cargo_packages[pkg_name.replace("-", "_")] = rel_root_str
                        break
        except Exception as e:
            logger.debug("Failed to parse Cargo.toml at %s: %s", c_path, e)

    def _detect_go_module(self) -> str | None:
        """Parse module name from root go.mod if present."""
        return self.go_module

    def _detect_cargo_package(self) -> str | None:
        """Parse package name from root Cargo.toml if present."""
        return self.cargo_package

    def _build_map(self) -> None:
        """Scan project_root in one pruned top-down walk to detect manifests and map modules."""
        src_dirs = set(self.SRC_DIRS)

        for root, dirs, files in os.walk(self.project_root):
            root_path = Path(root)
            rel_root = root_path.relative_to(self.project_root)
            rel_root_str = "" if rel_root == Path(".") else str(rel_root).replace("\\", "/")

            dirs[:] = [d for d in dirs if not self._is_dir_ignored(d, rel_root_str)]

            if "go.mod" in files:
                self._parse_go_mod(root_path / "go.mod", rel_root_str)
            if "Cargo.toml" in files:
                self._parse_cargo_toml(root_path / "Cargo.toml", rel_root_str)

            name_parts = [p for p in rel_root.parts if p != "."]

            for file in files:
                if not file.endswith(self.SUPPORTED_EXTENSIONS):
                    continue

                rel_path_str = f"{rel_root_str}/{file}" if rel_root_str else file
                if self.ignore_spec is not None and self.ignore_spec.match_file(rel_path_str):
                    continue

                self.known_files.add(rel_path_str)
                if rel_path_str.endswith(self.CPP_EXTENSIONS):
                    self._cpp_files.add(rel_path_str)

                base_name = file.rsplit(".", 1)[0]

                # Absolute mapping
                self._add_to_map(name_parts, base_name, rel_path_str)

                # Strip src_dir if present
                if name_parts and name_parts[0] in src_dirs:
                    self._add_to_map(name_parts[1:], base_name, rel_path_str)

    def _add_to_map(self, parts: list[str], base_name: str, path: str) -> None:
        is_index = base_name in ("__init__", "index") or (
            base_name == "mod" and path.endswith(".rs")
        )
        if is_index and parts:
            folder_mod = ".".join(parts)
            self._set_module_mapping(folder_mod, path)

        module_name = ".".join(parts) if base_name == "__init__" else ".".join([*parts, base_name])
        if module_name:
            self._set_module_mapping(module_name, path)

    def _set_module_mapping(self, module_name: str, path: str) -> None:
        """Sets a module mapping with deterministic priority for conflicts."""
        existing = self._module_map.get(module_name)
        if existing is not None:
            if existing == path:
                return
            # Priority order: prefer src/ and include/ over lib/, python/, or root
            existing_score = (
                2
                if existing.startswith(("src/", "include/"))
                else (1 if existing.startswith(("lib/", "python/")) else 0)
            )
            new_score = (
                2
                if path.startswith(("src/", "include/"))
                else (1 if path.startswith(("lib/", "python/")) else 0)
            )
            if new_score <= existing_score:
                logger.debug(
                    "Retaining existing mapping for '%s': '%s' over '%s'",
                    module_name,
                    existing,
                    path,
                )
                return
            logger.debug(
                "Overriding module mapping for '%s': replacing '%s' with '%s'",
                module_name,
                existing,
                path,
            )
            if self._path_to_modules is not None:
                old_modules = self._path_to_modules.get(existing)
                if old_modules is not None:
                    try:
                        old_modules.remove(module_name)
                    except ValueError:
                        pass
                    if not old_modules:
                        del self._path_to_modules[existing]
        self._module_map[module_name] = path
        if self._path_to_modules is not None:
            self._path_to_modules.setdefault(path, []).append(module_name)

    def add_file(self, rel_path: str) -> None:
        """Register a new or updated file in the module resolver."""
        rel_path_str = rel_path.replace("\\", "/")
        if rel_path_str.startswith("./"):
            rel_path_str = rel_path_str[2:]
        if not rel_path_str.endswith(self.SUPPORTED_EXTENSIONS):
            return
        if rel_path_str in self.known_files:
            return
        self.known_files.add(rel_path_str)
        self._sorted_known_files = None
        if rel_path_str.endswith(self.CPP_EXTENSIONS):
            self._cpp_files.add(rel_path_str)
        path_obj = Path(rel_path_str)
        name_parts = [p for p in path_obj.parent.parts if p != "."]
        base_name = path_obj.stem
        self._add_to_map(name_parts, base_name, rel_path_str)
        src_dirs = set(self.SRC_DIRS)
        if name_parts and name_parts[0] in src_dirs:
            self._add_to_map(name_parts[1:], base_name, rel_path_str)

    def remove_file(self, rel_path: str) -> None:
        """Remove a deleted file from the module resolver."""
        rel_path_str = rel_path.replace("\\", "/")
        if rel_path_str.startswith("./"):
            rel_path_str = rel_path_str[2:]
        if rel_path_str in self.known_files:
            self.known_files.remove(rel_path_str)
            self._sorted_known_files = None
        self._cpp_files.discard(rel_path_str)
        path_to_modules = self._ensure_path_to_modules()
        for k in path_to_modules.pop(rel_path_str, ()):
            self._module_map.pop(k, None)

    def resolve(self, module_name: str, current_file: str | None = None) -> str | None:
        """Resolves a module name to a relative path within the project."""
        if not module_name:
            return None

        # Universal TypeScript/Next.js/React path aliases (@/*, ~/*)
        if module_name.startswith(("@/", "~/")):
            sub = module_name[2:]
            for cand in (sub, f"src/{sub}"):
                matched = self._match_known_file(cand, current_file)
                if matched:
                    return matched

        # Go self-module path resolution across root or subproject go.mod
        for g_mod, g_dir in self.go_modules.items():
            if module_name == g_mod or module_name.startswith(f"{g_mod}/"):
                sub = module_name[len(g_mod) + 1 :] if module_name != g_mod else ""
                target_cand = f"{g_dir}/{sub}".strip("/") if g_dir else sub
                if target_cand:
                    matched = self._match_known_file(target_cand, current_file)
                    if matched:
                        return matched
                    if target_cand in self.known_files and target_cand.endswith(".go"):
                        return target_cand
                    prefix = f"{target_cand}/"
                    sorted_files = self._get_sorted_known_files()
                    idx = bisect_left(sorted_files, prefix)
                    while idx < len(sorted_files) and sorted_files[idx].startswith(prefix):
                        kf = sorted_files[idx]
                        if kf.endswith(".go"):
                            return kf
                        idx += 1

        # Rust crate package name resolution across root or subproject Cargo.toml
        for c_pkg, c_dir in self.cargo_packages.items():
            norm_mod = module_name.replace("::", "/").replace(".", "/")
            if norm_mod == c_pkg or norm_mod.startswith(f"{c_pkg}/"):
                sub = norm_mod[len(c_pkg) + 1 :] if norm_mod != c_pkg else ""
                if sub:
                    for cand in (
                        f"{c_dir}/src/{sub}".strip("/"),
                        f"{c_dir}/{sub}".strip("/"),
                        f"src/{sub}",
                        sub,
                    ):
                        matched = self._match_known_file(cand, current_file)
                        if matched:
                            return matched
                for lib_cand in (f"{c_dir}/src/lib.rs", "src/lib.rs"):
                    matched = self._match_known_file(lib_cand, current_file)
                    if matched:
                        return matched

        if module_name.startswith((".", "crate/", "super/")):
            return self._resolve_relative(module_name, current_file)

        res = self.module_map.get(module_name)
        if res:
            return res

        norm_slash = module_name.replace("\\", "/").lstrip("/")
        if "/" in norm_slash or norm_slash.endswith(self.SUPPORTED_EXTENSIONS):
            for cand in (norm_slash, *(f"{d}/{norm_slash}" for d in self.SRC_DIRS)):
                matched = self._match_known_file(cand, current_file)
                if matched:
                    return matched
            dot_base = norm_slash
            for ext in self.SUPPORTED_EXTENSIONS:
                if dot_base.endswith(ext):
                    dot_base = dot_base[: -len(ext)]
                    break
            dot_key = dot_base.replace("/", ".")
            if dot_key in self.module_map:
                return self.module_map[dot_key]

        if current_file:
            return self._resolve_relative(f"./{module_name}", current_file)

        return None

    def _resolve_relative(self, module_name: str, current_file: str | None) -> str | None:
        """Resolve Python dotted relative imports and JS/TS path imports."""
        if not current_file:
            return None

        norm_current = current_file.replace("\\", "/")
        current_dir = Path(norm_current).parent

        # Case 0: Rust crate:: and super:: relative module paths
        if module_name.startswith("crate/"):
            sub_path = module_name[6:]
            curr_str = str(current_dir).replace("\\", "/")
            candidates = [
                f"src/{sub_path}",
                sub_path,
                f"{curr_str}/{sub_path}" if curr_str != "." else sub_path,
            ]
            for prefix in candidates:
                norm_p = os.path.normpath(prefix).replace("\\", "/")
                res = self._match_known_file(norm_p, current_file)
                if res:
                    return res
            suffixes = (f"/{sub_path}.rs", f"/{sub_path}/mod.rs")
            exact = (f"{sub_path}.rs", f"{sub_path}/mod.rs")
            for kf in self._get_sorted_known_files():
                if kf.endswith(suffixes) or kf in exact:
                    return kf

        if module_name.startswith("super/"):
            return self._resolve_relative(f"../{module_name[6:]}", current_file)

        # Case 1: JS/TS slash-based relative import (e.g. './utils', '../components/Node')
        if "/" in module_name:
            raw_target = os.path.normpath(os.path.join(str(current_dir), module_name)).replace(
                "\\", "/"
            )
            if raw_target == ".":
                raw_target = ""
            elif raw_target.startswith("./"):
                raw_target = raw_target[2:]
            return self._match_known_file(raw_target, current_file)

        # Case 2: Python dot-based relative import (e.g. '.', '.base', '..resolver')
        dots = len(module_name) - len(module_name.lstrip("."))
        remainder = module_name[dots:]

        base_dir = current_dir
        for _ in range(dots - 1):
            base_dir = base_dir.parent

        if remainder:
            rel_parts = remainder.split(".")
            target_prefix = "/".join([*(p for p in base_dir.parts if p != "."), *rel_parts])
        else:
            target_prefix = "/".join(p for p in base_dir.parts if p != ".")

        return self._match_known_file(target_prefix, current_file)

    def _match_known_file(self, target_prefix: str, current_file: str | None = None) -> str | None:
        """Match a relative path prefix against indexed project files."""
        if target_prefix in self.known_files:
            return target_prefix

        sorted_files = self._get_sorted_known_files()
        if target_prefix:
            dot_prefix = f"{target_prefix}."
            slash_prefix = f"{target_prefix}/"
            first_idx = bisect_left(sorted_files, dot_prefix)
            if first_idx >= len(sorted_files) or not sorted_files[first_idx].startswith(
                (dot_prefix, slash_prefix)
            ):
                return None

        ext_order = list(self.SUPPORTED_EXTENSIONS)
        if current_file and "." in current_file:
            curr_ext = f".{current_file.rsplit('.', 1)[1]}"
            if curr_ext in ext_order:
                ext_order.remove(curr_ext)
                ext_order.insert(0, curr_ext)

        for ext in ext_order:
            candidate = f"{target_prefix}{ext}"
            if candidate in self.known_files:
                return candidate

        is_rust = current_file and current_file.endswith(".rs")
        is_js_ts = current_file and current_file.endswith((".js", ".jsx", ".ts", ".tsx"))
        if is_rust:
            index_bases = ("mod",)
        elif is_js_ts:
            index_bases = ("index", "__init__")
        else:
            index_bases = ("__init__", "index")

        for index_base in index_bases:
            for ext in ext_order:
                candidate = (
                    f"{target_prefix}/{index_base}{ext}" if target_prefix else f"{index_base}{ext}"
                )
                if candidate in self.known_files:
                    return candidate

        pkg_base = target_prefix.split("/")[-1] if target_prefix else ""
        if pkg_base:
            for ext in ext_order:
                candidate = f"{target_prefix}/{pkg_base}{ext}"
                if candidate in self.known_files:
                    return candidate
            prefix = f"{target_prefix}/"
            idx = bisect_left(sorted_files, prefix)
            while idx < len(sorted_files) and sorted_files[idx].startswith(prefix):
                kf = sorted_files[idx]
                if kf.endswith(self.SUPPORTED_EXTENSIONS):
                    return kf
                idx += 1

        return None

    def get_module_name(self, file_path: str) -> str | None:
        """Find the canonical module name for a file path."""
        src_dirs = set(self.SRC_DIRS)
        norm_path = file_path.replace("\\", "/")
        if norm_path.startswith("./"):
            norm_path = norm_path[2:]
        candidates = self._ensure_path_to_modules().get(norm_path)

        if candidates:
            for c in candidates:
                if not any(c.startswith(sd + ".") for sd in src_dirs) and c not in src_dirs:
                    return c
            return candidates[0]

        # Fallback: compute canonical module name from path segments
        path_obj = Path(norm_path)
        raw_parts = [p for p in path_obj.parent.parts if p not in (".", "")]
        parts = [
            p
            for i, p in enumerate(raw_parts)
            if not (p in src_dirs and (i == 0 or (i == 1 and raw_parts[0] not in src_dirs)))
        ]
        base = path_obj.stem
        if base in ("__init__", "index") or (base == "mod" and norm_path.endswith(".rs")):
            return ".".join(parts) if parts else None
        return ".".join([*parts, base]) if (parts or base) else None
