"""Documentation RAG catalog management, indexing, and hybrid retrieval service."""

from __future__ import annotations

import json
import logging
import os
import sys
import tomllib
from pathlib import Path
from typing import Any, Literal

from vibetrace.constants import IGNORED_DIRS_CASEFOLDED
from vibetrace.docs.chunker import HeadingChunk, chunk_markdown, chunk_pdf, chunk_text
from vibetrace.docs.db import DocDB, get_global_doc_db, get_local_doc_db
from vibetrace.docs.patterns import expand_pattern, is_pattern, split_pattern
from vibetrace.docs.schemas import DocCatalogInfo, DocChunkItem
from vibetrace.indexer.embeddings import EmbeddingEngine

logger = logging.getLogger(__name__)

ISO_LOCALE_CODES: frozenset[str] = frozenset(
    {
        "af",
        "ar",
        "az",
        "be",
        "bg",
        "bn",
        "bs",
        "ca",
        "cs",
        "da",
        "de",
        "el",
        "em",
        "en",
        "es",
        "et",
        "eu",
        "fa",
        "fi",
        "fil",
        "fr",
        "gl",
        "gu",
        "he",
        "hi",
        "hr",
        "hu",
        "hy",
        "id",
        "is",
        "it",
        "ja",
        "ka",
        "kk",
        "km",
        "kn",
        "ko",
        "lo",
        "lt",
        "lv",
        "mk",
        "ml",
        "mn",
        "mr",
        "ms",
        "my",
        "ne",
        "nl",
        "no",
        "pa",
        "pl",
        "pt",
        "pt-br",
        "ro",
        "ru",
        "si",
        "sk",
        "sl",
        "sq",
        "sr",
        "sv",
        "sw",
        "ta",
        "te",
        "th",
        "tr",
        "uk",
        "ur",
        "uz",
        "vi",
        "yo",
        "zh",
        "zh-hans",
        "zh-hant",
    }
)


def detect_path_locale(rel_path: str) -> str | None:
    """Return lowercase ISO locale segment from paths like `docs/<loc>/...`."""
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    if len(parts) >= 2 and parts[0].lower() == "docs":
        cand = parts[1].lower()
        if cand in ISO_LOCALE_CODES:
            return cand
    if parts and parts[0].lower() in ISO_LOCALE_CODES:
        return parts[0].lower()
    return None


def resolve_default_docs_dir(project_root: Path, preferred_locale: str = "en") -> str | None:
    """Auto-detect docs root, narrowing to `docs/<preferred_locale>` for multi-locale i18n trees."""
    docs_root = project_root / "docs"
    if not docs_root.is_dir():
        return None
    pref = preferred_locale.strip().lower() or "en"
    locale_dir = docs_root / pref
    if locale_dir.is_dir():
        try:
            locale_siblings = sum(
                1
                for child in docs_root.iterdir()
                if child.is_dir() and child.name.lower() in ISO_LOCALE_CODES
            )
            if locale_siblings >= 2:
                return f"docs/{pref}"
        except OSError:
            pass
    return "docs"


def get_global_config_path() -> Path:
    """Return path to user-global VibeTrace config (~/.vibetrace/config.toml)."""
    env_global = os.environ.get("VIBETRACE_GLOBAL_ROOT")
    p = (Path(env_global) if env_global else Path.home() / ".vibetrace") / "config.toml"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_project_config_path(project_root: Path) -> Path:
    """Return path to project .vibetrace.toml."""
    return project_root / ".vibetrace.toml"


def _read_catalogs_from_toml(path: Path) -> dict[str, list[str]]:
    """Parse [docs.catalogs] table of lists from a TOML file."""
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
        docs_sec = data.get("docs", {})
        catalogs = docs_sec.get("catalogs", {})
        res: dict[str, list[str]] = {}
        for k, v in catalogs.items():
            if isinstance(v, list):
                res[k] = [str(p) for p in v]
            elif isinstance(v, str):
                res[k] = [v]
        return res
    except (tomllib.TOMLDecodeError, OSError) as e:
        logger.warning("Failed to parse catalogs from TOML %s: %s", path, e)
        return {}


def _write_catalogs_to_toml(path: Path, catalogs: dict[str, list[str]]) -> None:
    """Persist [docs.catalogs] table into TOML file while preserving other sections."""
    lines: list[str] = []
    if path.is_file():
        try:
            content = path.read_text(encoding="utf-8")
            lines = content.splitlines()
        except OSError as e:
            logger.warning("Failed to read existing TOML %s: %s", path, e)
            lines = []

    # Strip existing [docs.catalogs] section
    filtered_lines: list[str] = []
    in_docs_catalogs = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if stripped == "[docs.catalogs]":
                in_docs_catalogs = True
                continue
            else:
                in_docs_catalogs = False
        if not in_docs_catalogs:
            filtered_lines.append(line)

    # Append new [docs.catalogs]
    if filtered_lines and filtered_lines[-1].strip():
        filtered_lines.append("")
    filtered_lines.append("[docs.catalogs]")
    for cat_name, paths in sorted(catalogs.items()):
        norm_paths = [p.replace("\\", "/") for p in paths]
        paths_json = ", ".join(json.dumps(p) for p in norm_paths)
        filtered_lines.append(f"{json.dumps(cat_name)} = [{paths_json}]")

    path.write_text("\n".join(filtered_lines) + "\n", encoding="utf-8")


class DocCatalogManager:
    """Manages local and global documentation catalogs."""

    @staticmethod
    def list_catalogs(project_root: Path | None = None) -> list[DocCatalogInfo]:
        """List all active documentation catalogs with local precedence."""
        global_cats = _read_catalogs_from_toml(get_global_config_path())
        local_cats: dict[str, list[str]] = {}
        if project_root:
            local_cats = _read_catalogs_from_toml(get_project_config_path(project_root))

        infos: list[DocCatalogInfo] = []
        global_db = get_global_doc_db()
        local_db = get_local_doc_db(project_root) if project_root else None

        g_summary = {s["catalog"]: s for s in global_db.get_catalogs_summary()}
        l_summary = {s["catalog"]: s for s in local_db.get_catalogs_summary()} if local_db else {}

        # 1. Local catalogs first (precedence)
        for name, paths in local_cats.items():
            stats = l_summary.get(name, {})
            infos.append(
                DocCatalogInfo(
                    name=name,
                    scope="local",
                    paths=paths,
                    doc_count=stats.get("doc_count", 0),
                    chunk_count=stats.get("chunk_count", 0),
                )
            )

        # 2. Global catalogs (only if not overridden locally)
        for name, paths in global_cats.items():
            if name in local_cats:
                continue
            stats = g_summary.get(name, {})
            infos.append(
                DocCatalogInfo(
                    name=name,
                    scope="global",
                    paths=paths,
                    doc_count=stats.get("doc_count", 0),
                    chunk_count=stats.get("chunk_count", 0),
                )
            )

        return infos

    @staticmethod
    def add_path(
        catalog_name: str,
        path_str: str,
        global_scope: bool = False,
        project_root: Path | None = None,
    ) -> None:
        """Add a directory path to a local or global documentation catalog."""
        cfg_file = (
            get_global_config_path()
            if global_scope
            else get_project_config_path(project_root or Path.cwd())
        )
        current = _read_catalogs_from_toml(cfg_file)
        norm_p = path_str.replace("\\", "/")
        if is_pattern(norm_p):
            split = split_pattern(norm_p, project_root or Path.cwd())
            if split is None or not split[1]:
                print(
                    f"Warning: '{norm_p}' looks like a glob pattern but is invalid "
                    "(empty, '..' segment, or no glob part); saved as literal entry",
                    file=sys.stderr,
                )
        if catalog_name not in current:
            current[catalog_name] = [norm_p]
        elif norm_p not in current[catalog_name]:
            current[catalog_name].append(norm_p)
        _write_catalogs_to_toml(cfg_file, current)

    @staticmethod
    def remove_catalog(
        catalog_name: str,
        global_scope: bool = False,
        project_root: Path | None = None,
    ) -> bool:
        """Remove a catalog from local or global config."""
        cfg_file = (
            get_global_config_path()
            if global_scope
            else get_project_config_path(project_root or Path.cwd())
        )
        current = _read_catalogs_from_toml(cfg_file)
        if catalog_name in current:
            del current[catalog_name]
            _write_catalogs_to_toml(cfg_file, current)
            return True
        return False


class DocIndexService:
    """Indexes files in documentation catalogs into SQLite FTS5 and vector tables."""

    SUPPORTED_DOC_EXTS = (".md", ".markdown", ".txt", ".pdf")
    MAX_DOC_FILE_SIZE: int = 10 * 1024 * 1024  # 10 MB ceiling to prevent runaway OOM

    @classmethod
    def _gather_path_candidates(cls, target_p: Path) -> list[Path]:
        if target_p.is_file():
            return [target_p] if target_p.suffix.lower() in cls.SUPPORTED_DOC_EXTS else []
        candidates: list[Path] = []
        for root, dirs, files in os.walk(target_p, followlinks=False):
            dirs[:] = [d for d in dirs if d.casefold() not in IGNORED_DIRS_CASEFOLDED]
            for f in files:
                p_file = Path(root) / f
                if p_file.suffix.lower() in cls.SUPPORTED_DOC_EXTS:
                    candidates.append(p_file)
        return candidates

    @classmethod
    def _is_valid_doc_file(cls, fpath: Path, seen_resolved: set[str]) -> bool:
        try:
            resolved_str = str(fpath.resolve())
        except Exception:
            resolved_str = str(fpath)

        if resolved_str in seen_resolved:
            return False
        seen_resolved.add(resolved_str)

        try:
            st = fpath.stat()
        except OSError:
            return False

        return st.st_size <= cls.MAX_DOC_FILE_SIZE

    @classmethod
    def _collect_catalog_files(
        cls, paths: list[str], base_dir: Path, confine_to_base: bool = True
    ) -> tuple[list[Path], list[str]]:
        seen_resolved: set[str] = set()
        matched: list[Path] = []
        warnings: list[str] = []
        base_resolved = base_dir.resolve() if confine_to_base else None

        for p_str in paths:
            target_p = Path(p_str)
            if not target_p.is_absolute():
                target_p = base_dir / target_p

            if is_pattern(p_str) and not target_p.exists():
                if base_resolved is not None:
                    split = split_pattern(p_str, base_dir)
                    if split is not None:
                        try:
                            pattern_base_resolved = split[0].resolve()
                        except OSError:
                            warnings.append(
                                f"catalog entry '{p_str}' could not be resolved "
                                f"under '{base_dir}'; skipped"
                            )
                            continue
                        if not pattern_base_resolved.is_relative_to(base_resolved):
                            warnings.append(
                                f"catalog entry '{p_str}' resolves outside '{base_dir}'; skipped"
                            )
                            continue
                files, entry_warnings = expand_pattern(p_str, base_dir)
                warnings.extend(entry_warnings)
            elif target_p.exists():
                if base_resolved is not None:
                    try:
                        target_resolved = target_p.resolve()
                    except OSError:
                        warnings.append(
                            f"catalog entry '{p_str}' could not be resolved "
                            f"under '{base_dir}'; skipped"
                        )
                        continue
                    if not target_resolved.is_relative_to(base_resolved):
                        warnings.append(
                            f"catalog entry '{p_str}' resolves outside '{base_dir}'; skipped"
                        )
                        continue
                files = cls._gather_path_candidates(target_p)
            else:
                if base_resolved is not None:
                    try:
                        target_resolved = target_p.resolve()
                    except OSError:
                        target_resolved = None
                    if target_resolved is not None and not target_resolved.is_relative_to(
                        base_resolved
                    ):
                        warnings.append(
                            f"catalog entry '{p_str}' resolves outside '{base_dir}'; skipped"
                        )
                        continue
                msg = f"catalog entry '{p_str}' does not exist under '{base_dir}'; skipped"
                warnings.append(msg)
                continue

            for fpath in files:
                if base_resolved is not None:
                    try:
                        fpath_resolved = fpath.resolve()
                    except OSError:
                        warnings.append(
                            f"catalog file '{fpath}' could not be resolved "
                            f"under '{base_dir}'; skipped"
                        )
                        continue
                    if not fpath_resolved.is_relative_to(base_resolved):
                        warnings.append(
                            f"catalog file '{fpath}' resolves outside '{base_dir}'; skipped"
                        )
                        continue
                if cls._is_valid_doc_file(fpath, seen_resolved):
                    matched.append(fpath)

        return matched, warnings

    @classmethod
    def index_catalog(
        cls,
        catalog_name: str,
        paths: list[str],
        db: DocDB,
        base_dir: Path,
        force: bool = False,
        confine_to_base: bool = True,
    ) -> dict[str, Any]:
        """Index all documentation files within the given paths for a catalog."""
        indexed_files = 0
        total_chunks = 0
        engine = EmbeddingEngine(project_root=base_dir)
        eff_engine = engine if engine.is_available() else None

        files_to_index, warnings = cls._collect_catalog_files(
            paths, base_dir, confine_to_base=confine_to_base
        )
        file_states = db.get_catalog_file_states(catalog_name)
        seen_rel_files: set[str] = set()

        extracted: list[tuple[str, float, list[HeadingChunk]]] = []
        doc_items: list[tuple[str | None, str]] = []

        for fpath in files_to_index:
            rel_file = (
                str(fpath.relative_to(base_dir)).replace("\\", "/")
                if fpath.is_relative_to(base_dir)
                else str(fpath).replace("\\", "/")
            )
            seen_rel_files.add(rel_file)
            try:
                mtime = fpath.stat().st_mtime
            except OSError:
                continue

            state = file_states.get(rel_file)
            if (
                not force
                and state is not None
                and abs(state[0] - mtime) < 1e-4
                and (state[1] or eff_engine is None)
            ):
                continue

            chunks = cls._extract_chunks(fpath)
            if chunks is None:
                continue
            if len(chunks) == 0:
                if state is not None:
                    extracted.append((rel_file, mtime, []))
                continue

            extracted.append((rel_file, mtime, chunks))
            for c in chunks:
                doc_items.append((c.heading_path, c.content))

        all_embeddings: list[list[float]] | None = None
        if doc_items and eff_engine:
            try:
                all_embeddings = eff_engine.embed_documents(doc_items)
            except Exception as exc:
                logger.warning("Document embedding generation failed: %s", exc)
                warnings.append(f"embeddings skipped: {exc}")
                all_embeddings = None

        if extracted:
            batch_entries: list[
                tuple[str, float, list[HeadingChunk], list[list[float]] | None]
            ] = []
            emb_offset = 0
            for rel_file, mtime, chunks in extracted:
                if not chunks:
                    batch_entries.append((rel_file, mtime, [], None))
                    continue
                n_chunks = len(chunks)
                file_embs = (
                    all_embeddings[emb_offset : emb_offset + n_chunks]
                    if all_embeddings is not None
                    else None
                )
                emb_offset += n_chunks
                batch_entries.append((rel_file, mtime, chunks, file_embs))
                indexed_files += 1
                total_chunks += n_chunks

            db.upsert_files_batch(catalog_name, batch_entries)

        # Clean up deleted files from this catalog only if whole directory/paths were scanned
        # Avoid deleting siblings when indexing a single specific file
        is_targeted_file = False
        if len(paths) == 1 and not is_pattern(paths[0]):
            single = Path(paths[0])
            if not single.is_absolute():
                single = base_dir / single
            is_targeted_file = single.is_file()

        if not is_targeted_file:
            stored_files = list(file_states.keys())
            all_patterns_zero = (
                bool(paths)
                and all(is_pattern(p) for p in paths)
                and not files_to_index
                and bool(stored_files)
            )
            if all_patterns_zero:
                warnings.append(
                    f"catalog '{catalog_name}': all entries are patterns and matched 0 files; "
                    "existing chunks kept (possible typo or wrong base)"
                )
            else:
                removed = [fp for fp in stored_files if fp not in seen_rel_files]
                for old_fp in removed:
                    db.delete_file_chunks(catalog_name, old_fp)
                if removed:
                    preview = ", ".join(removed[:5]) + (" ..." if len(removed) > 5 else "")
                    warnings.append(
                        f"catalog '{catalog_name}': removed {len(removed)} file(s) "
                        f"no longer selected: {preview}"
                    )

        return {"files": indexed_files, "chunks": total_chunks, "warnings": warnings}

    @classmethod
    def _extract_chunks(cls, fpath: Path) -> list[HeadingChunk] | None:
        try:
            ext = fpath.suffix.lower()
            if ext in (".md", ".markdown"):
                content = fpath.read_text(encoding="utf-8", errors="replace")
                return chunk_markdown(content)
            elif ext == ".pdf":
                return chunk_pdf(fpath)
            else:
                content = fpath.read_text(encoding="utf-8", errors="replace")
                return chunk_text(content)
        except Exception as e:
            logger.warning("Failed to extract chunks from %s: %s", fpath, e)
            return None


class DocSearchService:
    """Executes 2-stream hybrid RRF search across local and global documentation stores."""

    @classmethod
    def _resolve_query_vector(cls, query: str, project_root: Path | None) -> list[float] | None:
        engine = EmbeddingEngine(project_root=project_root)
        if not engine.is_available():
            return None
        try:
            vec = engine.embed_query(query, task="docs")
            return vec or None
        except Exception as e:
            logger.warning("Failed to embed search query: %s", e)
            return None

    @classmethod
    def _fuse_rrf_results(
        cls,
        bm25_hits: list[tuple[Literal["local", "global"], dict[str, Any]]],
        vec_hits: list[tuple[Literal["local", "global"], dict[str, Any]]],
        limit: int,
        preferred_locale: str = "en",
        strict_locale: str | None = None,
    ) -> list[DocChunkItem]:
        rrf_scores: dict[str, float] = {}
        chunk_map: dict[str, tuple[Literal["local", "global"], dict[str, Any]]] = {}
        sources_map: dict[str, set[str]] = {}
        pref_loc = (preferred_locale or "en").strip().lower()
        strict_loc = strict_locale.strip().lower() if strict_locale else None

        def _accept_and_weight(item: dict[str, Any]) -> float | None:
            path_loc = detect_path_locale(str(item.get("file_path") or ""))
            if strict_loc is not None and path_loc is not None and path_loc != strict_loc:
                return None
            if path_loc is None or path_loc == pref_loc:
                return 1.5
            return 0.5

        for rank, (sc, item) in enumerate(bm25_hits, start=1):
            mult = _accept_and_weight(item)
            if mult is None:
                continue
            cid = f"{sc}:{item['id']}"
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (mult / (60.0 + rank))
            chunk_map[cid] = (sc, item)
            sources_map.setdefault(cid, set()).add("bm25")

        for rank, (sc, item) in enumerate(vec_hits, start=1):
            mult = _accept_and_weight(item)
            if mult is None:
                continue
            cid = f"{sc}:{item['id']}"
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (mult / (60.0 + rank))
            chunk_map[cid] = (sc, item)
            sources_map.setdefault(cid, set()).add("vector")

        sorted_items = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        results: list[DocChunkItem] = []
        for cid, score in sorted_items[:limit]:
            sc, item = chunk_map[cid]
            results.append(
                DocChunkItem(
                    id=item["id"],
                    catalog=item["catalog"],
                    scope=sc,
                    file_path=item["file_path"],
                    heading_path=item["heading_path"],
                    start_line=item["start_line"],
                    end_line=item["end_line"],
                    content=item["content"],
                    score=round(score, 6),
                    match_sources=sorted(sources_map.get(cid, set())),
                )
            )
        return results

    @classmethod
    def search(
        cls,
        query: str,
        catalog: str | None = None,
        scope: Literal["local", "global", "all"] = "local",
        project_root: Path | None = None,
        limit: int = 5,
        locale: str | None = None,
    ) -> list[DocChunkItem]:
        """Search documentation using hybrid reciprocal rank fusion."""
        limit = max(1, min(50, limit))
        preferred_locale = "en"
        if locale:
            preferred_locale = locale.strip().lower()
        elif project_root:
            try:
                from vibetrace.config import load_config

                preferred_locale = load_config(project_root).docs.preferred_locale.strip().lower()
            except Exception:
                preferred_locale = "en"

        targets: list[tuple[DocDB, Literal["local", "global"]]] = []

        # If a specific catalog is requested, prioritize local over global shadowing
        if catalog and project_root and scope in ("local", "all"):
            local_cats = _read_catalogs_from_toml(get_project_config_path(project_root))
            if catalog in local_cats:
                targets.append((get_local_doc_db(project_root), "local"))

        if not targets:
            if scope in ("local", "all") and project_root:
                targets.append((get_local_doc_db(project_root), "local"))
            if scope in ("global", "all"):
                targets.append((get_global_doc_db(), "global"))

        cand_limit = max(limit * 4, 20)
        q_vec = cls._resolve_query_vector(query, project_root)
        bm25_hits: list[tuple[Literal["local", "global"], dict[str, Any]]] = []
        vec_hits: list[tuple[Literal["local", "global"], dict[str, Any]]] = []

        for db, sc in targets:
            with db.connection_scope():
                for r in db.search_bm25(query, catalog=catalog, limit=cand_limit):
                    bm25_hits.append((sc, r))

                if q_vec:
                    for r in db.search_vector(q_vec, catalog=catalog, limit=cand_limit):
                        vec_hits.append((sc, r))

        return cls._fuse_rrf_results(
            bm25_hits,
            vec_hits,
            limit,
            preferred_locale=preferred_locale,
            strict_locale=locale,
        )
