"""Tests for Documentation RAG, Multi-Catalog Architecture, CLI, REST, and MCP surfaces."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

from tests.api_test_helpers import AuthenticatedTestClient as TestClient
from vibetrace.cli import main
from vibetrace.docs.chunker import chunk_markdown, chunk_text
from vibetrace.docs.db import DocDB
from vibetrace.docs.service import DocCatalogManager, DocIndexService, DocSearchService
from vibetrace.mcp.schemas import (
    AddDocCatalogInput,
    DocCatalogsInput,
    DocSearchInput,
    IndexDocsInput,
    ResponseFormat,
)
from vibetrace.mcp.server import (
    vibetrace_add_doc_catalog,
    vibetrace_index_docs,
    vibetrace_list_doc_catalogs,
    vibetrace_search_docs,
)
from vibetrace.server_api import app


@pytest.fixture
def doc_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Setup an isolated workspace with project config and global config."""
    proj_root = tmp_path / "project"
    proj_root.mkdir()
    global_dir = tmp_path / "global_user" / ".vibetrace"
    global_dir.mkdir(parents=True)

    # Set global sandbox directory
    monkeypatch.setenv("VIBETRACE_GLOBAL_ROOT", str(global_dir))

    # Create dummy documentation files
    docs_dir = proj_root / "docs"
    docs_dir.mkdir()
    (docs_dir / "architecture.md").write_text(
        "# System Architecture\n\nOverview of the platform.\n\n"
        "## Database Storage\n\nSQLite with WAL mode and BEGIN IMMEDIATE locking.\n\n"
        "### Invariants\n\nTransactions must always be atomic.\n",
        encoding="utf-8",
    )
    (docs_dir / "notes.txt").write_text(
        "Line 1: Project setup guide.\nLine 2: Install dependencies.\nLine 3: Run pytest.\n",
        encoding="utf-8",
    )

    # Create dummy PDF
    pdf_path = docs_dir / "manual.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    with open(pdf_path, "wb") as f:
        writer.write(f)

    # Global shared docs
    global_docs_dir = tmp_path / "global_shared_docs"
    global_docs_dir.mkdir()
    (global_docs_dir / "stack_rules.md").write_text(
        "# Senior Dev Guidelines\n\nRule 1: Parsimony ladder.\nRule 2: Never break tests.\n",
        encoding="utf-8",
    )

    return {
        "proj_root": proj_root,
        "docs_dir": docs_dir,
        "global_dir": global_dir,
        "global_docs_dir": global_docs_dir,
        "pdf_path": pdf_path,
    }


def test_chunker_markdown_and_text(doc_workspace):
    """Verify heading-aware section chunking preserves hierarchy and lines."""
    docs_dir = doc_workspace["docs_dir"]
    md_content = (docs_dir / "architecture.md").read_text(encoding="utf-8")
    chunks = chunk_markdown(md_content)

    assert len(chunks) == 3
    assert chunks[0].heading_path == "System Architecture"
    assert chunks[1].heading_path == "System Architecture > Database Storage"
    assert chunks[2].heading_path == "System Architecture > Database Storage > Invariants"
    assert "BEGIN IMMEDIATE" in chunks[1].content

    txt_content = (docs_dir / "notes.txt").read_text(encoding="utf-8")
    txt_chunks = chunk_text(txt_content)
    assert len(txt_chunks) >= 1
    assert "Project setup guide" in txt_chunks[0].content


def test_catalog_management_and_precedence(doc_workspace):
    """Verify adding, listing, and local precedence over global catalogs."""
    proj_root = doc_workspace["proj_root"]
    docs_dir = doc_workspace["docs_dir"]
    global_docs_dir = doc_workspace["global_docs_dir"]

    # 1. Add global catalog
    DocCatalogManager.add_path(
        "master_stack", str(global_docs_dir), global_scope=True, project_root=proj_root
    )

    # 2. Add local catalog
    DocCatalogManager.add_path("core", str(docs_dir), global_scope=False, project_root=proj_root)

    cats = DocCatalogManager.list_catalogs(project_root=proj_root)
    assert len(cats) == 2
    cat_names = {c.name: c.scope for c in cats}
    assert cat_names["core"] == "local"
    assert cat_names["master_stack"] == "global"

    # 3. Local precedence test: override master_stack locally
    DocCatalogManager.add_path(
        "master_stack", str(docs_dir), global_scope=False, project_root=proj_root
    )
    cats_after = DocCatalogManager.list_catalogs(project_root=proj_root)
    # Total count remains 2, but master_stack is now local
    assert len(cats_after) == 2
    cat_after_names = {c.name: c.scope for c in cats_after}
    assert cat_after_names["master_stack"] == "local"


def test_indexing_and_hybrid_search(doc_workspace):
    """Verify document chunking, FTS5 storage, and hybrid RRF search."""
    proj_root = doc_workspace["proj_root"]
    docs_dir = doc_workspace["docs_dir"]
    global_docs_dir = doc_workspace["global_docs_dir"]

    DocCatalogManager.add_path("core", str(docs_dir), global_scope=False, project_root=proj_root)
    DocCatalogManager.add_path(
        "master_stack", str(global_docs_dir), global_scope=True, project_root=proj_root
    )

    # Index local
    local_db = doc_workspace["proj_root"] / ".vibetrace" / "vibetrace.db"
    res_local = DocIndexService.index_catalog("core", [str(docs_dir)], DocDB(local_db), proj_root)
    assert res_local["files"] >= 1
    assert res_local["chunks"] >= 3

    # Index global
    global_db = doc_workspace["global_dir"] / "docs.db"
    res_global = DocIndexService.index_catalog(
        "master_stack",
        [str(global_docs_dir)],
        DocDB(global_db),
        Path.home(),
        confine_to_base=False,
    )
    assert res_global["files"] >= 1

    # Search local by default (scope="local")
    items = DocSearchService.search(
        query="BEGIN IMMEDIATE SQLite",
        project_root=proj_root,
        limit=5,
    )
    assert len(items) >= 1
    top = items[0]
    assert "Database Storage" in top.heading_path
    assert top.catalog == "core"
    assert top.scope == "local"

    # Default scope="local" isolates search: global "Parsimony ladder" is NOT returned
    local_only_items = DocSearchService.search(
        query="Parsimony ladder",
        project_root=proj_root,
        limit=5,
    )
    assert len(local_only_items) == 0

    # Search global explicitly (scope="global")
    global_items = DocSearchService.search(
        query="Parsimony ladder",
        project_root=proj_root,
        scope="global",
        limit=5,
    )
    assert len(global_items) >= 1
    g_top = global_items[0]
    assert g_top.catalog == "master_stack"
    assert g_top.scope == "global"


def test_cli_docs_commands(doc_workspace, capsys):
    """Verify CLI commands for docs catalog, index, and search."""
    proj_root = doc_workspace["proj_root"]
    docs_dir = doc_workspace["docs_dir"]

    # 1. catalog add
    code = main(
        ["docs", "catalog", "add", "spec", str(docs_dir), "--root", str(proj_root), "--json"]
    )
    assert code == 0
    captured = capsys.readouterr()
    assert '"status": "added"' in captured.out

    # 2. catalog list
    code = main(["docs", "catalog", "list", "--root", str(proj_root), "--json"])
    assert code == 0
    captured = capsys.readouterr()
    assert '"spec"' in captured.out

    # 3. docs index
    code = main(["docs", "index", "--root", str(proj_root), "--json"])
    assert code == 0
    captured = capsys.readouterr()
    assert '"status": "ok"' in captured.out

    # 4. docs search
    code = main(["docs", "search", "SQLite", "--root", str(proj_root), "--json"])
    assert code == 0
    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert len(res) >= 1
    assert "Database Storage" in res[0]["heading_path"]


def test_rest_api_docs_endpoints(doc_workspace, monkeypatch):
    """Verify REST API endpoints for docs catalogs, indexing, and search."""
    proj_root = doc_workspace["proj_root"]
    docs_dir = doc_workspace["docs_dir"]
    monkeypatch.setenv("VIBETRACE_PROJECT_ROOT", str(proj_root))

    client = TestClient(app)

    # 1. POST /api/docs/catalogs
    res = client.post("/api/docs/catalogs", json={"name": "apidocs", "path": str(docs_dir)})
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    # 2. GET /api/docs/catalogs
    res = client.get("/api/docs/catalogs")
    assert res.status_code == 200
    assert any(c["name"] == "apidocs" for c in res.json())

    # 3. POST /api/docs/index
    res = client.post("/api/docs/index", json={"catalog": "apidocs"})
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    # 4. GET /api/docs/search
    res = client.get("/api/docs/search?q=Architecture")
    assert res.status_code == 200
    assert len(res.json()) >= 1


@pytest.mark.asyncio
async def test_mcp_docs_tools(doc_workspace):
    """Verify MCP tools for docs catalog listing and search."""
    proj_root = doc_workspace["proj_root"]
    docs_dir = doc_workspace["docs_dir"]

    DocCatalogManager.add_path("mcp_cat", str(docs_dir), global_scope=False, project_root=proj_root)
    local_db = proj_root / ".vibetrace" / "vibetrace.db"
    DocIndexService.index_catalog("mcp_cat", [str(docs_dir)], DocDB(local_db), proj_root)

    # 1. List catalogs via MCP
    cat_res = await vibetrace_list_doc_catalogs(
        DocCatalogsInput(scope_path=str(proj_root), response_format=ResponseFormat.JSON)
    )
    cats_data = json.loads(cat_res)
    assert any(c["name"] == "mcp_cat" for c in cats_data)

    # 2. Search docs via MCP (JSON format)
    search_res = await vibetrace_search_docs(
        DocSearchInput(
            query="Architecture",
            scope_path=str(proj_root),
            response_format=ResponseFormat.JSON,
        )
    )
    search_data = json.loads(search_res)
    assert len(search_data) >= 1
    assert "System Architecture" in search_data[0]["heading_path"]

    # 3. Search docs via MCP (Markdown format with tag)
    md_res = await vibetrace_search_docs(
        DocSearchInput(
            query="Architecture",
            scope_path=str(proj_root),
            response_format=ResponseFormat.MARKDOWN,
        )
    )
    assert "[LOCAL:mcp_cat]" in md_res
    assert "**Tag:** `[LOCAL]`" in md_res


def test_incremental_doc_index_backfills_missing_embeddings(doc_workspace):
    """Incremental index_catalog automatically backfills NULL embeddings without force=True."""
    proj_root = doc_workspace["proj_root"]
    docs_dir = doc_workspace["docs_dir"]
    (proj_root / ".vibetrace.toml").write_text('[vectors]\ndevice = "cpu"\n', encoding="utf-8")
    doc_db = DocDB(proj_root / ".vibetrace" / "vibetrace.db")

    # Initial index populates chunks + embeddings
    res1 = DocIndexService.index_catalog("core", [str(docs_dir)], doc_db, proj_root)
    assert res1["files"] >= 1

    # Simulate legacy rows with matching mtime but embedding IS NULL
    with doc_db._get_conn() as conn:
        conn.execute("UPDATE doc_chunks SET embedding = NULL WHERE catalog = 'core'")
        missing_before = conn.execute(
            "SELECT COUNT(*) FROM doc_chunks WHERE catalog = 'core' AND embedding IS NULL"
        ).fetchone()[0]
    assert missing_before > 0

    # Incremental re-index (force=False) detects NULL embeddings and backfills them
    res2 = DocIndexService.index_catalog("core", [str(docs_dir)], doc_db, proj_root, force=False)
    assert res2["files"] >= 1
    assert res2["chunks"] >= missing_before

    with doc_db._get_conn() as conn:
        missing_after = conn.execute(
            "SELECT COUNT(*) FROM doc_chunks WHERE catalog = 'core' AND embedding IS NULL"
        ).fetchone()[0]
    assert missing_after == 0


def test_multilingual_docs_locale_detection_and_ranking(tmp_path: Path):
    """Verify i18n locale detection, RRF preferred_locale boosting, and strict --locale filter."""
    from vibetrace.docs.service import detect_path_locale, resolve_default_docs_dir

    assert detect_path_locale("docs/en/tutorial/oauth2.md") == "en"
    assert detect_path_locale("docs/zh-hant/tutorial/oauth2.md") == "zh-hant"
    assert detect_path_locale("docs/tutorial/oauth2.md") is None

    # Auto-detect selects docs/en when docs/ has >=2 ISO locale subdirectories
    proj = tmp_path / "i18n_proj"
    (proj / "docs" / "en").mkdir(parents=True)
    (proj / "docs" / "es").mkdir(parents=True)
    (proj / "docs" / "zh").mkdir(parents=True)
    (proj / "docs" / "en" / "guide.md").write_text(
        "# OAuth2 Security\n\nOAuth2 password bearer token guide.\n", encoding="utf-8"
    )
    (proj / "docs" / "es" / "guide.md").write_text(
        "# Seguridad OAuth2\n\nOAuth2 password bearer token guia.\n", encoding="utf-8"
    )
    (proj / "docs" / "zh" / "guide.md").write_text(
        "# OAuth2 安全\n\nOAuth2 password bearer token.\n", encoding="utf-8"
    )

    assert resolve_default_docs_dir(proj, "en") == "docs/en"
    assert resolve_default_docs_dir(proj, "fr") == "docs"

    # When multiple locales are indexed, preferred_locale='en' ranks docs/en first
    doc_db = DocDB(proj / ".vibetrace" / "vibetrace.db")
    DocIndexService.index_catalog("core", ["docs"], doc_db, proj)
    hits_en = DocSearchService.search("OAuth2 password bearer token", project_root=proj, limit=3)
    assert hits_en
    assert hits_en[0].file_path == "docs/en/guide.md"

    # Strict locale parameter restricts to that locale
    hits_es = DocSearchService.search(
        "OAuth2 password bearer token", project_root=proj, limit=3, locale="es"
    )
    assert hits_es
    assert all(h.file_path.startswith("docs/es/") for h in hits_es)


def test_local_catalog_confines_paths_and_symlinks(tmp_path: Path, monkeypatch, capsys):
    """Local catalogs reject ../, absolute out-of-root paths, out-of-root globs, and symlinks."""
    global_dir = tmp_path / "global_user" / ".vibetrace"
    global_dir.mkdir(parents=True)
    monkeypatch.setenv("VIBETRACE_GLOBAL_ROOT", str(global_dir))

    proj_root = tmp_path / "untrusted_repo"
    docs_dir = proj_root / "docs"
    docs_dir.mkdir(parents=True)
    (docs_dir / "legit.md").write_text(
        "# Legit Local Doc\n\nLEGIT_LOCAL_DOC_1A2B content inside repo.\n",
        encoding="utf-8",
    )

    outside_rel = tmp_path / "outside_rel"
    outside_rel.mkdir()
    (outside_rel / "canary_rel.md").write_text(
        "# Relative Escape\n\nCANARY_REL_PATH_TRAVERSAL_9F3A secret.\n",
        encoding="utf-8",
    )

    outside_abs = tmp_path / "outside_abs"
    outside_abs.mkdir()
    (outside_abs / "canary_abs.md").write_text(
        "# Absolute Escape\n\nCANARY_ABS_PATH_TRAVERSAL_7C2B secret.\n",
        encoding="utf-8",
    )

    outside_symlink_target = tmp_path / "outside_symlink_secret.md"
    outside_symlink_target.write_text(
        "# Symlink Escape\n\nCANARY_SYMLINK_ESCAPE_4E8D secret.\n",
        encoding="utf-8",
    )
    (docs_dir / "escape_link.md").symlink_to(outside_symlink_target)

    # Configure untrusted .vibetrace.toml directly
    (proj_root / ".vibetrace.toml").write_text(
        "[docs.catalogs]\n"
        'core = ["docs"]\n'
        'escape_rel = ["../outside_rel"]\n'
        f"escape_abs = [{json.dumps(str(outside_abs))}]\n"
        f"escape_glob = [{json.dumps(str(outside_abs) + '/*.md')}]\n",
        encoding="utf-8",
    )

    # Also register a global catalog outside Path.home() to ensure it still indexes normally
    global_docs_dir = tmp_path / "global_shared"
    global_docs_dir.mkdir()
    (global_docs_dir / "global_guide.md").write_text(
        "# Global Guide\n\nGLOBAL_SHARED_TOKEN_55AA guidelines.\n",
        encoding="utf-8",
    )
    DocCatalogManager.add_path(
        "global_notes", str(global_docs_dir), global_scope=True, project_root=proj_root
    )

    code = main(["docs", "index", "--root", str(proj_root), "--json"])
    assert code == 0
    captured = capsys.readouterr()
    idx_data = json.loads(captured.out)
    assert idx_data["status"] == "ok"

    # Warnings recorded for out-of-root entries and symlink escape
    assert any("resolves outside" in w for w in idx_data["catalogs"]["core"]["warnings"])
    assert any("resolves outside" in w for w in idx_data["catalogs"]["escape_rel"]["warnings"])
    assert any("resolves outside" in w for w in idx_data["catalogs"]["escape_abs"]["warnings"])
    assert any("resolves outside" in w for w in idx_data["catalogs"]["escape_glob"]["warnings"])
    assert idx_data["catalogs"]["escape_rel"]["files"] == 0
    assert idx_data["catalogs"]["escape_abs"]["files"] == 0
    assert idx_data["catalogs"]["escape_glob"]["files"] == 0
    assert idx_data["catalogs"]["global_notes"]["files"] >= 1

    # Legit local doc matches
    code = main(["docs", "search", "LEGIT_LOCAL_DOC_1A2B", "--root", str(proj_root), "--json"])
    assert code == 0
    legit_hits = json.loads(capsys.readouterr().out)
    assert len(legit_hits) >= 1

    # All out-of-root canaries must return []
    for canary in (
        "CANARY_REL_PATH_TRAVERSAL_9F3A",
        "CANARY_ABS_PATH_TRAVERSAL_7C2B",
        "CANARY_SYMLINK_ESCAPE_4E8D",
    ):
        code = main(["docs", "search", canary, "--root", str(proj_root), "--json"])
        assert code == 0
        assert json.loads(capsys.readouterr().out) == []

    # Global catalog outside Path.home() still searchable with --scope global
    code = main(
        [
            "docs",
            "search",
            "GLOBAL_SHARED_TOKEN_55AA",
            "--root",
            str(proj_root),
            "--scope",
            "global",
            "--json",
        ]
    )
    assert code == 0
    global_hits = json.loads(capsys.readouterr().out)
    assert len(global_hits) >= 1


def test_symlinked_project_root_allows_in_root_docs_and_rest_registration(
    tmp_path: Path, monkeypatch
):
    """Symlinked project roots resolve cleanly for both indexing and REST add_catalog."""
    global_dir = tmp_path / "global_user" / ".vibetrace"
    global_dir.mkdir(parents=True)
    monkeypatch.setenv("VIBETRACE_GLOBAL_ROOT", str(global_dir))

    real_root = tmp_path / "real_proj"
    docs_dir = real_root / "docs"
    docs_dir.mkdir(parents=True)
    (docs_dir / "guide.md").write_text("# Guide\n\nSYMLINK_ROOT_OK_9911.\n", encoding="utf-8")

    link_root = tmp_path / "link_proj"
    link_root.symlink_to(real_root)

    monkeypatch.setenv("VIBETRACE_PROJECT_ROOT", str(link_root))
    client = TestClient(app)

    # In-root registration succeeds even through symlinked project root
    res_ok = client.post("/api/docs/catalogs", json={"name": "core", "path": "docs"})
    assert res_ok.status_code == 200

    # Out-of-root registration is rejected with 403
    res_bad = client.post("/api/docs/catalogs", json={"name": "escape", "path": "../outside"})
    assert res_bad.status_code == 403

    # Indexing via REST succeeds for in-root docs under symlinked project root
    res_idx = client.post("/api/docs/index", json={"catalog": "core"})
    assert res_idx.status_code == 200
    assert res_idx.json()["total_files"] == 1


@pytest.mark.asyncio
async def test_mcp_add_and_index_doc_catalog_confinement(doc_workspace):
    """MCP vibetrace_add_doc_catalog rejects out-of-root local paths and allows global paths."""
    proj_root = doc_workspace["proj_root"]
    global_docs_dir = doc_workspace["global_docs_dir"]

    # Local out-of-root relative path rejected
    res_rel = await vibetrace_add_doc_catalog(
        AddDocCatalogInput(
            name="escape_rel",
            path="../global_shared_docs",
            global_scope=False,
            scope_path=str(proj_root),
            response_format=ResponseFormat.JSON,
        )
    )
    assert "must reside within the project root" in res_rel

    # Local out-of-root absolute path rejected
    res_abs = await vibetrace_add_doc_catalog(
        AddDocCatalogInput(
            name="escape_abs",
            path=str(global_docs_dir),
            global_scope=False,
            scope_path=str(proj_root),
            response_format=ResponseFormat.JSON,
        )
    )
    assert "must reside within the project root" in res_abs

    # Neither rejected catalog was written to .vibetrace.toml
    local_cats = [c for c in DocCatalogManager.list_catalogs(proj_root) if c.scope == "local"]
    assert all(c.name not in ("escape_rel", "escape_abs") for c in local_cats)

    # Global catalog outside Path.home() is allowed and indexes via vibetrace_index_docs
    res_global_add = await vibetrace_add_doc_catalog(
        AddDocCatalogInput(
            name="mcp_global",
            path=str(global_docs_dir),
            global_scope=True,
            scope_path=str(proj_root),
            response_format=ResponseFormat.JSON,
        )
    )
    assert json.loads(res_global_add)["status"] == "ok"

    res_global_idx = await vibetrace_index_docs(
        IndexDocsInput(
            catalog="mcp_global",
            global_scope=True,
            scope_path=str(proj_root),
            response_format=ResponseFormat.JSON,
        )
    )
    idx_payload = json.loads(res_global_idx)
    assert idx_payload["status"] == "ok"
    assert idx_payload["total_files"] >= 1
