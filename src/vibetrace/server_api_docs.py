"""REST API endpoints for documentation catalogs and RAG retrieval."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from vibetrace.config import resolve_project_root
from vibetrace.docs.db import get_global_doc_db, get_local_doc_db
from vibetrace.docs.schemas import DocCatalogInfo, DocChunkItem
from vibetrace.docs.service import DocCatalogManager, DocIndexService, DocSearchService

docs_router = APIRouter(prefix="/api/docs", tags=["docs"])


def _get_project_root() -> Path:
    return resolve_project_root()


class AddCatalogRequest(BaseModel):
    name: str = Field(..., min_length=1)
    path: str = Field(..., min_length=1)
    global_scope: bool = False


class IndexCatalogRequest(BaseModel):
    catalog: str | None = None
    global_scope: bool = False
    force: bool = False


@docs_router.get("/catalogs", response_model=list[DocCatalogInfo])
def list_catalogs() -> list[DocCatalogInfo]:
    """List all configured documentation catalogs with local precedence."""
    return DocCatalogManager.list_catalogs(project_root=_get_project_root())


@docs_router.post("/catalogs")
def add_catalog(body: AddCatalogRequest) -> dict[str, Any]:
    """Add a directory path to a local documentation catalog."""
    if body.global_scope:
        raise HTTPException(
            status_code=403,
            detail="Global documentation catalogs cannot be modified over HTTP.",
        )
    root = _get_project_root()
    root_resolved = root.resolve()
    candidate = Path(body.path)
    resolved = (
        candidate.resolve() if candidate.is_absolute() else (root_resolved / candidate).resolve()
    )
    if not resolved.is_relative_to(root_resolved):
        raise HTTPException(
            status_code=403,
            detail="Documentation catalog path must reside within the project root.",
        )
    DocCatalogManager.add_path(
        catalog_name=body.name,
        path_str=body.path,
        global_scope=False,
        project_root=root,
    )
    return {"status": "ok", "catalog": body.name, "path": body.path, "global": False}


@docs_router.delete("/catalogs/{name}")
def remove_catalog(name: str, global_scope: bool = False) -> dict[str, Any]:
    """Remove a documentation catalog from configuration."""
    if global_scope:
        raise HTTPException(
            status_code=403,
            detail="Global documentation catalogs cannot be modified over HTTP.",
        )
    root = _get_project_root()
    ok = DocCatalogManager.remove_catalog(catalog_name=name, global_scope=False, project_root=root)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Catalog '{name}' not found")
    return {"status": "ok", "catalog": name, "global": False}


@docs_router.post("/index")
def index_documentation(body: IndexCatalogRequest) -> dict[str, Any]:
    """Trigger indexing for documentation catalogs."""
    root = _get_project_root()
    cats = DocCatalogManager.list_catalogs(project_root=root)
    if body.catalog:
        cats = [c for c in cats if c.name == body.catalog]
        if not cats:
            raise HTTPException(status_code=404, detail=f"Catalog '{body.catalog}' not found")

    if body.global_scope:
        cats = [c for c in cats if c.scope == "global"]

    total_files = 0
    total_chunks = 0
    results: dict[str, Any] = {}

    for c in cats:
        db = get_global_doc_db() if c.scope == "global" else get_local_doc_db(root)
        base_dir = Path.home() if c.scope == "global" else root
        res = DocIndexService.index_catalog(
            c.name,
            c.paths,
            db,
            base_dir,
            force=body.force,
            confine_to_base=(c.scope != "global"),
        )
        results[c.name] = res
        total_files += res["files"]
        total_chunks += res["chunks"]

    return {
        "status": "ok",
        "total_files": total_files,
        "total_chunks": total_chunks,
        "catalogs": results,
    }


@docs_router.get("/search", response_model=list[DocChunkItem])
def search_documentation(
    q: str = Query(..., min_length=1, description="Search query string"),
    catalog: str | None = Query(None, description="Scope search to specific catalog"),
    scope: Literal["all", "local", "global"] = Query("local", description="Search scope"),
    limit: int = Query(5, ge=1, le=50, description="Maximum chunks to return"),
    locale: str | None = Query(None, description="Strict locale code filter (e.g. 'en', 'es')"),
) -> list[DocChunkItem]:
    """Execute hybrid RRF search over documentation chunks."""
    root = _get_project_root()
    return DocSearchService.search(
        query=q,
        catalog=catalog,
        scope=scope,
        project_root=root,
        limit=limit,
        locale=locale,
    )


@docs_router.get("/check")
def check_docs_drift() -> dict[str, Any]:
    """Audit documentation for dead or broken codebase symbol references."""
    from vibetrace.docs.symbol_linker import SymbolDocLinker
    from vibetrace.indexer.db import IndexerDB

    root = _get_project_root()
    db_path = root / ".vibetrace" / "vibetrace.db"
    if not db_path.is_file():
        raise HTTPException(status_code=400, detail="VibeTrace index not found. Run index first.")
    db = IndexerDB(db_path)
    try:
        with db.connection_scope():
            report = SymbolDocLinker.audit_doc_links(root, db)
        return report.model_dump()
    finally:
        db.close()


@docs_router.post("/sync-links")
def sync_doc_links() -> dict[str, Any]:
    """Synchronize bi-directional links between documentation and AST symbols."""
    from vibetrace.docs.symbol_linker import SymbolDocLinker
    from vibetrace.indexer.db import IndexerDB

    root = _get_project_root()
    db_path = root / ".vibetrace" / "vibetrace.db"
    if not db_path.is_file():
        raise HTTPException(status_code=400, detail="VibeTrace index not found. Run index first.")
    db = IndexerDB(db_path)
    try:
        with db.connection_scope():
            count = SymbolDocLinker.sync_links(root, db)
        return {"status": "ok", "synced_links": count}
    finally:
        db.close()
