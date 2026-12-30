import asyncio
import hashlib
import hmac
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.types import ASGIApp, Receive, Scope, Send

from vibetrace.constants import DEFAULT_MAX_DEPTH, MAX_TRAVERSAL_DEPTH
from vibetrace.indexer.watcher import start_observer, stop_observer
from vibetrace.server_api_docs import docs_router
from vibetrace.server_api_engineering import get_engineering_router
from vibetrace.server_api_project import get_project_router
from vibetrace.server_api_saved_traces import get_saved_traces_router
from vibetrace.services.graph_service import (
    analyze_file_dependencies,
    build_call_stack,
    build_call_tree,
    compute_impact_analysis,
    find_symbol_references,
    get_code_slice,
    get_context_for_path,
    get_downstream_reachable_symbols,
    normalize_path,
    read_file_lines,
    trace_execution_path,
)
from vibetrace.services.split_audit_service import (
    audit_splits,
    record_split_approval,
)


class ReindexPayload(BaseModel):
    """Payload to trigger project or file reindexing via REST API."""

    file_path: str | None = None
    force: bool = False
    embed: bool = False
    docs: bool = True
    verbose: bool = False


class AgentFocusPayload(BaseModel):
    """Payload broadcast to Map Room UI when an AI agent queries VibeTrace."""

    type: str = "agent_focus"
    event_type: str
    node_ids: list[str] = Field(default_factory=list)
    summary: str = ""
    from_symbol: str | None = None
    to_symbol: str | None = None


class SplitApprovePayload(BaseModel):
    """Payload to approve an architectural split bifurcation."""

    symbol: str
    qualified_name: str | None = None
    file_path: str = ""
    code_hash: str = ""
    branches: list[str] = Field(default_factory=list)
    status: str = "approved"
    rationale: str = "Architectural review verified"
    reviewed_by: str = "developer"


class SecurityApprovePayload(BaseModel):
    """Payload to record a security exception in .vibetrace/security.toml."""

    finding_id: str
    rule_id: str
    file_path: str
    code_hash: str
    rationale: str = "Security review verified"
    severity: str = "HIGH"
    status: str = "APPROVED"
    reviewed_by: str = "developer"
    category: str = "ast_pattern"
    symbol_name: str | None = None
    tag: str | None = None


class SecurityRemediatePayload(BaseModel):
    """Payload to generate structured remediation guidance for a security finding."""

    finding_id: str | None = None
    file_path: str | None = None


class HooksActionPayload(BaseModel):
    """Payload to install or uninstall automated git hooks for the project."""

    action: Literal["install", "uninstall"] = "install"
    provider: Literal["auto", "lefthook", "git"] = "auto"


class SkillInstallPayload(BaseModel):
    """Payload to install or synchronize the vibetrace-navigator skill."""

    global_install: bool = False


class SessionAuthPayload(BaseModel):
    """Payload to exchange a VibeTrace API token for an HttpOnly session cookie."""

    token: str


class QualityApprovePayload(BaseModel):
    """Payload to record a quality exception in .vibetrace/quality.toml."""

    finding_id: str
    rule_id: str
    file_path: str
    code_hash: str
    rationale: str = "Code quality review verified"
    severity: str = "HIGH"
    status: str = "APPROVED"
    reviewed_by: str = "developer"
    category: str = "cognitive_complexity"
    symbol_name: str | None = None
    tag: str | None = "intentional"


# Global Managers
class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket, subprotocol: str | None = None) -> None:
        await websocket.accept(subprotocol=subprotocol)
        self.active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.discard(websocket)

    async def broadcast(self, message: str) -> None:
        conns = list(self.active_connections)
        if not conns:
            return

        async def _safe_send(ws: WebSocket) -> None:
            try:
                await ws.send_text(message)
            except Exception:
                self.disconnect(ws)

        await asyncio.gather(*(_safe_send(c) for c in conns), return_exceptions=True)


manager = ConnectionManager()
root_override = os.environ.get("VIBETRACE_PROJECT_ROOT")
db, project_root = get_context_for_path(".", root_override=root_override)


# Lifespan for Watcher
@asynccontextmanager
async def lifespan(app: FastAPI):
    from vibetrace.observability import configure_logging

    configure_logging(project_root=project_root)
    loop = asyncio.get_running_loop()

    def on_change() -> None:
        asyncio.run_coroutine_threadsafe(manager.broadcast("refresh"), loop)

    observer = None
    try:
        if Path(project_root).is_dir():
            observer = start_observer(str(project_root), db, on_change)
    except Exception as exc:
        print(f"Warning: Failed to start filesystem observer on {project_root}: {exc}")

    yield

    if observer is not None:
        stop_observer(observer)
    try:
        db.close()
    except Exception:
        pass


app = FastAPI(title="VibeTrace API", lifespan=lifespan)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return unified JSON error responses for unhandled REST API exceptions."""
    from vibetrace.observability import format_error_dict

    verbose_q = request.query_params.get("verbose", "").strip().lower() in ("1", "true", "yes")
    payload = format_error_dict(
        exc,
        context=f"{request.method} {request.url.path}",
        verbose=verbose_q,
    )
    return JSONResponse(status_code=500, content=payload)


_LOOPBACK_ORIGIN_PATTERN = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"
_LOOPBACK_ORIGIN_RE = re.compile(_LOOPBACK_ORIGIN_PATTERN)
_MUTATING_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_DEFAULT_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})
_HOST_HEADER_RE = re.compile(r"^(\[[0-9a-fA-F:]+\]|[^:\s/]+)(?::(\d{1,5}))?$")
_GENERATED_API_TOKEN = secrets.token_urlsafe(32)
_SESSION_COOKIE_NAME = "vibetrace_session"
_SESSION_TTL_SECONDS = 12 * 60 * 60
_CONSUMED_BOOTSTRAP_TOKEN_HASHES: set[str] = set()


def get_api_token() -> str:
    """Return the configured VIBETRACE_API_TOKEN or the auto-generated session token."""
    env_token = os.environ.get("VIBETRACE_API_TOKEN", "").strip()
    if env_token:
        return env_token
    return _GENERATED_API_TOKEN


def _get_session_signing_key() -> bytes:
    """Derive a session-signing key from the active API token without exposing the raw token."""
    return hmac.new(
        get_api_token().encode("utf-8"),
        b"vibetrace-session-v1",
        hashlib.sha256,
    ).digest()


def _create_session_cookie_value(now: int | None = None) -> str:
    """Create a signed session cookie value bound to the active API token."""
    issued_at = int(time.time()) if now is None else int(now)
    nonce = secrets.token_urlsafe(16)
    payload = f"{issued_at}.{nonce}"
    sig = hmac.new(
        _get_session_signing_key(),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{sig}"


def _is_valid_session_cookie(cookie_value: str | None, now: int | None = None) -> bool:
    """Validate a signed HttpOnly session cookie value."""
    if not cookie_value:
        return False
    parts = cookie_value.strip().split(".")
    if len(parts) != 3:
        return False
    issued_str, nonce, provided_sig = parts
    if not nonce or not provided_sig:
        return False
    try:
        issued_at = int(issued_str)
    except ValueError:
        return False
    current_time = int(time.time()) if now is None else int(now)
    if issued_at > current_time + 60 or current_time - issued_at > _SESSION_TTL_SECONDS:
        return False
    payload = f"{issued_str}.{nonce}"
    expected_sig = hmac.new(
        _get_session_signing_key(),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)


def _is_https_request(request: Request) -> bool:
    """Return True if the request arrived over HTTPS directly or via a TLS proxy."""
    if request.url.scheme.lower() == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    first_proto = forwarded_proto.split(",")[0].strip().lower()
    return first_proto == "https"


def _set_session_cookie(response: Response, request: Request) -> None:
    """Attach the signed HttpOnly SameSite=Strict session cookie to a response."""
    response.set_cookie(
        key=_SESSION_COOKIE_NAME,
        value=_create_session_cookie_value(),
        max_age=_SESSION_TTL_SECONDS,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_is_https_request(request),
    )


def _consume_bootstrap_token(candidate: str) -> bool:
    """Validate and consume a one-time bootstrap token from VIBETRACE_BOOTSTRAP_TOKEN."""
    expected_bootstrap = os.environ.get("VIBETRACE_BOOTSTRAP_TOKEN", "").strip()
    if not expected_bootstrap or not candidate:
        return False
    token_hash = hashlib.sha256(expected_bootstrap.encode("utf-8")).hexdigest()
    if token_hash in _CONSUMED_BOOTSTRAP_TOKEN_HASHES:
        return False
    if hmac.compare_digest(candidate, expected_bootstrap):
        _CONSUMED_BOOTSTRAP_TOKEN_HASHES.add(token_hash)
        return True
    return False


def _authenticate_bootstrap_token(candidate: str) -> bool:
    """Validate a one-time bootstrap token or the active API token."""
    trimmed = candidate.strip()
    if not trimmed:
        return False
    if _consume_bootstrap_token(trimmed):
        return True
    return hmac.compare_digest(trimmed, get_api_token())


def _bootstrap_redirect_response(request: Request) -> RedirectResponse:
    """Issue a session cookie and redirect to / without leaving any token in the URL."""
    response = RedirectResponse(url="/", status_code=303, headers={"Cache-Control": "no-store"})
    _set_session_cookie(response, request)
    return response


def _normalize_host_entry(raw_host: str) -> str:
    """Normalize a configured host entry (lowercase, bracket bare IPv6 literals)."""
    host = raw_host.strip().lower()
    if not host:
        return ""
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def _get_allowed_hosts() -> frozenset[str]:
    """Return allowed Host header hostnames (loopback + explicitly bound host)."""
    allowed = set(_DEFAULT_LOOPBACK_HOSTS)
    bind_host = _normalize_host_entry(os.environ.get("VIBETRACE_BIND_HOST", ""))
    if bind_host:
        allowed.add(bind_host)
    extra_hosts = os.environ.get("VIBETRACE_ALLOWED_HOSTS", "")
    for entry in extra_hosts.split(","):
        norm = _normalize_host_entry(entry)
        if norm:
            allowed.add(norm)
    return frozenset(allowed)


def _is_valid_host_header(host_header: str) -> bool:
    """Validate Host header against loopback hosts and any explicitly bound interface."""
    candidate = host_header.strip().lower()
    if not candidate:
        return False
    match = _HOST_HEADER_RE.match(candidate)
    if not match:
        return False
    hostname = match.group(1)
    port_str = match.group(2)
    if port_str is not None:
        port = int(port_str)
        if port < 1 or port > 65535:
            return False
    return hostname in _get_allowed_hosts()


def _is_allowed_origin(origin: str) -> bool:
    """Return True if Origin is a loopback origin or matches an explicitly bound host."""
    if _LOOPBACK_ORIGIN_RE.match(origin):
        return True
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    norm_host = _normalize_host_entry(parsed.hostname)
    return norm_host in _get_allowed_hosts()


class _HostValidationMiddleware:
    """ASGI middleware rejecting non-loopback Host headers before routing (anti-DNS-rebinding)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type in ("http", "websocket"):
            headers = scope.get("headers") or []
            host_values = [
                value.decode("latin-1") for key, value in headers if key.lower() == b"host"
            ]
            if len(host_values) != 1 or not _is_valid_host_header(host_values[0]):
                if scope_type == "http":
                    response = JSONResponse(
                        status_code=400,
                        content={"detail": "Invalid Host header"},
                    )
                    await response(scope, receive, send)
                    return
                await send({"type": "websocket.close", "code": 1008})
                return
        await self.app(scope, receive, send)


def get_active_project_root() -> Path:
    """Resolve the active project root, honoring VIBETRACE_PROJECT_ROOT if set."""
    env_root = os.environ.get("VIBETRACE_PROJECT_ROOT")
    if env_root and Path(env_root).is_dir():
        return Path(env_root).resolve()
    return Path(project_root).resolve()


@app.middleware("http")
async def _api_security_middleware(request: Request, call_next):
    """Enforce Origin checks on mutating routes and Bearer or session cookie auth on /api/*."""
    if request.method == "OPTIONS":
        return await call_next(request)

    path = request.url.path
    if path == "/api" or path.startswith("/api/"):
        if request.method in _MUTATING_HTTP_METHODS:
            origin = request.headers.get("origin", "").strip()
            if origin and not _is_allowed_origin(origin):
                return JSONResponse(status_code=403, content={"detail": "Forbidden origin"})
            if not origin:
                referer = request.headers.get("referer", "").strip()
                if referer and not _is_allowed_origin(referer):
                    return JSONResponse(status_code=403, content={"detail": "Forbidden origin"})
            sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
            if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
                return JSONResponse(status_code=403, content={"detail": "Forbidden origin"})

        # Session exchange endpoint validates the submitted token directly.
        if path == "/api/auth/session" and request.method == "POST":
            return await call_next(request)

        expected_token = get_api_token()
        auth_header = request.headers.get("authorization", "")
        provided = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
        bearer_valid = bool(provided) and hmac.compare_digest(provided, expected_token)
        cookie_valid = _is_valid_session_cookie(request.cookies.get(_SESSION_COOKIE_NAME))
        if not (bearer_valid or cookie_valid):
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized"},
                headers={"Cache-Control": "no-store"},
            )

    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    # Loopback only: a wildcard would let any website read project source via the API.
    allow_origin_regex=_LOOPBACK_ORIGIN_PATTERN,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Outermost middleware: reject non-loopback Host headers before CORS or routing.
app.add_middleware(_HostValidationMiddleware)


@app.post("/api/auth/session")
def create_auth_session(payload: SessionAuthPayload, request: Request) -> JSONResponse:
    """Validate an API token and issue a signed HttpOnly SameSite=Strict session cookie."""
    provided = payload.token.strip()
    if not provided or not hmac.compare_digest(provided, get_api_token()):
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid API token"},
            headers={"Cache-Control": "no-store"},
        )
    response = JSONResponse(
        status_code=200,
        content={"authenticated": True},
        headers={"Cache-Control": "no-store"},
    )
    _set_session_cookie(response, request)
    return response


@app.get("/api/auth/session")
def get_auth_session() -> JSONResponse:
    """Confirm whether the caller holds a valid authenticated session or Bearer token."""
    return JSONResponse(
        status_code=200,
        content={"authenticated": True},
        headers={"Cache-Control": "no-store"},
    )


@app.delete("/api/auth/session")
def delete_auth_session(request: Request) -> JSONResponse:
    """Clear the VibeTrace session cookie."""
    response = JSONResponse(
        status_code=200,
        content={"authenticated": False},
        headers={"Cache-Control": "no-store"},
    )
    response.delete_cookie(
        key=_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_is_https_request(request),
    )
    return response


@app.get("/auth/bootstrap")
def bootstrap_auth_session(request: Request, token: str = Query(default="")) -> Response:
    """Exchange a one-time bootstrap token or API token for a session cookie and redirect to /."""
    if not _authenticate_bootstrap_token(token):
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid or expired bootstrap token"},
            headers={"Cache-Control": "no-store"},
        )
    return _bootstrap_redirect_response(request)


app.include_router(docs_router)
app.include_router(get_saved_traces_router(lambda: db))
app.include_router(get_project_router())
app.include_router(get_engineering_router(lambda: db))


@app.get("/api/hooks")
def get_hooks_endpoint():
    """Inspect current git hook installation status."""
    from vibetrace.indexer.hooks import get_hooks_status

    return get_hooks_status(Path(project_root))


@app.post("/api/hooks")
def post_hooks_endpoint(payload: HooksActionPayload):
    """Install or uninstall automated git hooks for the project."""
    from vibetrace.indexer.hooks import install_hooks, uninstall_hooks

    if payload.action == "install":
        ok, msg = install_hooks(Path(project_root), provider=payload.provider)
    else:
        ok, msg = uninstall_hooks(Path(project_root))

    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "ok", "action": payload.action, "message": msg}


@app.get("/api/health")
def get_health():
    """Return lightweight daemon liveness status and total graph node/edge counts."""
    total_nodes, total_edges = db.get_graph_counts()
    return {
        "status": "ok",
        "total_nodes": total_nodes,
        "total_edges": total_edges,
    }


@app.get("/api/graph")
def get_graph(
    file_path: str | None = None,
    mode: Literal["full", "roots", "slice", "summary", "packages"] | None = Query(default=None),
    node_ids: str | None = Query(default=None),
    show_anonymous: bool = Query(default=False),
    include_docstring: bool = Query(default=True),
    q: str | None = Query(default=None),
    kind: str | None = Query(default=None),
):
    """
    Return nodes and edges.
    - Default (no mode): backward-compatible full or file_path-filtered graph.
    - mode="roots": bounded initial Explorer root slice + total counts (omits docstring).
    - mode="slice": refresh specific revealed node_ids + induced edges + counts (omits docstring).
    - mode="summary": lightweight symbol listing for TreeSidebar (omits docstring/edges).
    - mode="packages": backend-aggregated directory package graph for Full Map view.
    - mode="full": full or file_path-filtered graph without docstring.
    """
    if mode == "roots":
        return db.get_root_slice_graph_data(show_anonymous=show_anonymous)
    if mode == "slice":
        ids = [nid.strip() for nid in (node_ids or "").split(",") if nid.strip()]
        return db.get_slice_graph_data(ids, show_anonymous=show_anonymous)
    if mode == "summary":
        return db.get_graph_summary_data(show_anonymous=show_anonymous, q=q, kind=kind)
    if mode == "packages":
        return db.get_package_graph_data()
    if file_path:
        norm_file = normalize_path(file_path, Path(project_root))
        return db.get_graph_data(
            norm_file, include_docstring=(include_docstring and mode != "full")
        )
    return db.get_graph_data(None, include_docstring=(include_docstring and mode != "full"))


@app.get("/api/node/{node_id}/neighbors")
def get_node_neighbors(
    node_id: str,
    direction: Literal["up", "down", "both"] = Query(default="both"),
    all_relations: bool = Query(default=False),
):
    """
    Return immediate 1-hop caller and/or callee neighbors for a node.
    Used for instant, lightweight progressive drill-down in the Map Room.
    """
    with db.connection_scope():
        node = db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")

        rel_types = (
            None if all_relations else ("calls", "routes", "inherits", "implements", "imports")
        )
        callers = []
        callees = []

        if direction in ("up", "both"):
            callers = db.get_neighbors(node_id, "up", relation_types=rel_types)
        if direction in ("down", "both"):
            callees = db.get_neighbors(node_id, "down", relation_types=rel_types)

        # Collect unique neighbor nodes and edges
        neighbor_nodes = []
        edges = []
        seen_nodes = set()

        for c in callers:
            nid = c["neighbor_id"]
            if nid not in seen_nodes:
                seen_nodes.add(nid)
                neighbor_nodes.append(
                    {
                        "id": nid,
                        "name": c["name"],
                        "qualified_name": c["qualified_name"],
                        "kind": c["kind"],
                        "file_path": c["file_path"],
                        "start_line": c["start_line"],
                        "end_line": c["end_line"],
                        "signature": c["signature"],
                    }
                )
            edges.append(
                {
                    "from_node_id": nid,
                    "to_node_id": node_id,
                    "relation_type": c["relation_type"],
                    "call_line": c["call_line"],
                }
            )

        for c in callees:
            nid = c["neighbor_id"]
            if nid not in seen_nodes:
                seen_nodes.add(nid)
                neighbor_nodes.append(
                    {
                        "id": nid,
                        "name": c["name"],
                        "qualified_name": c["qualified_name"],
                        "kind": c["kind"],
                        "file_path": c["file_path"],
                        "start_line": c["start_line"],
                        "end_line": c["end_line"],
                        "signature": c["signature"],
                    }
                )
            edges.append(
                {
                    "from_node_id": node_id,
                    "to_node_id": nid,
                    "relation_type": c["relation_type"],
                    "call_line": c["call_line"],
                }
            )

        all_ids = [node_id, *(n["id"] for n in neighbor_nodes)]
        counts = db.get_node_neighbor_counts(all_ids)
    center_counts = counts.get(node_id, {})
    center_node = {
        **node,
        "total_callers": center_counts.get("total_callers", len(callers)),
        "total_callees": center_counts.get("total_callees", len(callees)),
    }
    for n in neighbor_nodes:
        nc = counts.get(n["id"], {})
        n["total_callers"] = nc.get("total_callers", 0)
        n["total_callees"] = nc.get("total_callees", 0)

    return {
        "center_node": center_node,
        "nodes": neighbor_nodes,
        "edges": edges,
        "caller_count": len(callers),
        "callee_count": len(callees),
    }


@app.get("/api/trace")
def get_trace(
    from_symbol: str = Query(..., min_length=1),
    to_symbol: str = Query(..., min_length=1),
    max_depth: int = Query(default=DEFAULT_MAX_DEPTH, ge=1, le=MAX_TRAVERSAL_DEPTH),
    engine: str = Query(default="bfs", pattern="^(bfs|cte)$"),
    detect_splits: bool = Query(default=True),
):
    """Compute shortest execution tracepath(s) between two symbols via BFS or recursive CTE."""
    res = trace_execution_path(
        db, from_symbol, to_symbol, max_depth=max_depth, engine=engine, detect_splits=detect_splits
    )
    return res.model_dump()


@app.get("/api/reachable")
def get_reachable_symbols(
    from_symbol: str = Query(..., min_length=1),
    max_depth: int = Query(default=DEFAULT_MAX_DEPTH, ge=1, le=MAX_TRAVERSAL_DEPTH),
):
    """Get all downstream reachable symbols from a given start symbol."""
    symbols = get_downstream_reachable_symbols(db, from_symbol, max_depth=max_depth)
    return {
        "from_symbol": from_symbol,
        "count": len(symbols),
        "reachable_symbols": symbols,
    }


@app.get("/api/splits/audit")
def get_splits_audit(
    symbol: str | None = Query(default=None),
):
    """Audits detected architectural bifurcations against .vibetrace/splits.toml baseline."""
    report = audit_splits(db, Path(project_root), symbol=symbol)
    return report.model_dump()


@app.post("/api/splits/approve")
def approve_split_endpoint(payload: SplitApprovePayload):
    """Records architectural approval of a code split with deterministic SHA-256 hash."""
    path = record_split_approval(
        project_root=Path(project_root),
        symbol=payload.symbol,
        qualified_name=payload.qualified_name or payload.symbol,
        file_path=payload.file_path,
        code_hash=payload.code_hash,
        branches=payload.branches,
        status=payload.status,
        rationale=payload.rationale,
        reviewed_by=payload.reviewed_by,
    )
    return {"status": "ok", "baseline_path": str(path)}


@app.get("/api/security/audit")
def get_security_audit_endpoint(
    file_path: str | None = Query(default=None),
    skip_deps: bool = Query(default=False),
    update: bool = Query(default=False),
    no_taint: bool = Query(default=False),
    scan_all: bool = Query(default=False),
    include_tests: bool = Query(default=False),
    skip_trivy: bool = Query(default=False),
    skip_semgrep: bool = Query(default=False),
    enable_sonar: bool = Query(default=False),
    image_tag: str | None = Query(default=None),
    persist_report: bool = Query(default=False),
):
    """Audits codebase and dependencies for security flaws against .vibetrace/security.toml."""
    if image_tag is not None:
        from vibetrace.security.adapters.trivy import validate_image_tag

        try:
            image_tag = validate_image_tag(image_tag)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    from vibetrace.security.service import SecurityService

    try:
        report = SecurityService.audit_project(
            db=db,
            project_root=Path(project_root),
            file_filter=file_path,
            check_dependencies=not skip_deps,
            force_update_cves=update,
            analyze_taint=not no_taint,
            include_tests=include_tests,
            enable_trivy=not skip_trivy,
            enable_semgrep=not skip_semgrep,
            enable_sonar=enable_sonar,
            scan_all=scan_all,
            image_tag=image_tag,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if persist_report:
        from vibetrace.services.report_store import ReportStore

        ReportStore.save_split_report(
            project_root=Path(project_root),
            domain="security",
            findings=report.findings,
            approve_hint="vibetrace audit security approve",
        )
    return report.model_dump()


@app.post("/api/security/approve")
def approve_security_exception_endpoint(payload: SecurityApprovePayload):
    """Records an accepted security exception into .vibetrace/security.toml baseline."""
    from vibetrace.security.service import SecurityService

    SecurityService.record_exception(
        project_root=Path(project_root),
        finding_id=payload.finding_id,
        rule_id=payload.rule_id,
        file_path=payload.file_path,
        code_hash=payload.code_hash,
        rationale=payload.rationale,
        severity=payload.severity,
        status=payload.status,
        reviewed_by=payload.reviewed_by,
        category=payload.category,
        symbol_name=payload.symbol_name,
        tag=payload.tag,
    )
    return {"status": "ok", "baseline_file": ".vibetrace/security.toml"}


@app.post("/api/security/remediate")
def remediate_security_finding_endpoint(payload: SecurityRemediatePayload):
    """Generates AI remediation guidance and compliant replacement snippets."""
    from vibetrace.security.service import SecurityService

    try:
        return SecurityService.build_remediation_bundle(
            db=db,
            project_root=Path(project_root),
            finding_id=payload.finding_id,
            file_filter=payload.file_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/quality/audit")
def get_quality_audit_endpoint(
    file_path: str | None = Query(default=None),
    threshold: int = Query(default=15),
    include_tests: bool = Query(default=False),
    typecheck: bool = Query(default=False),
    enable_sonar: bool = Query(default=False),
    scan_all: bool = Query(default=False),
    persist_report: bool = Query(default=False),
):
    """Audits codebase for complexity and smells against .vibetrace/quality.toml."""
    from vibetrace.quality.service import QualityService

    report = QualityService.audit_project(
        db=db,
        project_root=Path(project_root),
        file_filter=file_path,
        complexity_threshold=threshold,
        include_tests=include_tests,
        typecheck=typecheck,
        enable_sonar=enable_sonar,
        scan_all=scan_all,
        allow_local_tools=False,
    )
    if persist_report:
        from vibetrace.services.report_store import ReportStore

        ReportStore.save_split_report(
            project_root=Path(project_root),
            domain="quality",
            findings=report.findings,
            approve_hint="vibetrace audit quality approve",
        )
    return report.model_dump()


@app.post("/api/quality/approve")
def approve_quality_exception_endpoint(payload: QualityApprovePayload):
    """Records an accepted quality exception into .vibetrace/quality.toml baseline."""
    from vibetrace.quality.service import QualityService

    QualityService.record_exception(
        project_root=Path(project_root),
        finding_id=payload.finding_id,
        rule_id=payload.rule_id,
        file_path=payload.file_path,
        code_hash=payload.code_hash,
        rationale=payload.rationale,
        severity=payload.severity,
        status=payload.status,
        reviewed_by=payload.reviewed_by,
        category=payload.category,
        symbol_name=payload.symbol_name,
        tag=payload.tag,
    )
    return {"status": "ok", "baseline_file": ".vibetrace/quality.toml"}


@app.get("/api/call-tree")
def get_call_tree(
    symbol: str = Query(..., min_length=1),
    depth: int = Query(default=3, ge=1, le=10),
    file_path: str | None = Query(default=None),
):
    """Explore top-down execution call-tree from an entry point."""
    norm_file = normalize_path(file_path, Path(project_root)) if file_path else None
    res = build_call_tree(db, symbol, max_depth=depth, file_path=norm_file)
    return res.model_dump()


@app.get("/api/call-stack")
def get_call_stack_endpoint(
    symbol: str = Query(..., min_length=1),
    direction: Literal["up", "down", "both"] = Query(default="both"),
    depth: int = Query(default=3, ge=1, le=10),
    file_path: str | None = Query(default=None),
    all_relations: bool = Query(default=False),
):
    """Explore bidirectional execution call stack (callers up, callees down, or both)."""
    norm_file = normalize_path(file_path, Path(project_root)) if file_path else None
    rel_types = None if all_relations else ("calls", "routes")
    found, output, start_nodes = build_call_stack(
        db,
        symbol,
        direction=direction,
        max_depth=depth,
        file_path=norm_file,
        relation_types=rel_types,
    )
    if not found:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not found in index")
    return {
        "found": True,
        "symbol": symbol,
        "direction": direction,
        "depth": depth,
        "call_stack": output,
        "nodes": [n["id"] for n in start_nodes],
    }


@app.get("/api/source")
def get_source(
    file_path: str = Query(..., min_length=1),
    start_line: int | None = Query(default=None, ge=1),
    end_line: int | None = Query(default=None, ge=1),
):
    """Safely return a 1-indexed source code slice from an indexed project file."""
    # Serve only indexed source files so secrets (.env, keys) are never exposed.
    norm_path = normalize_path(file_path, Path(project_root))
    if db.get_file_hash(norm_path) is None:
        raise HTTPException(status_code=404, detail=f"File not indexed: '{file_path}'")
    try:
        snippet, s_line, e_line = read_file_lines(
            Path(project_root), norm_path, start_line, end_line
        )
        return {
            "file_path": norm_path,
            "start_line": s_line,
            "end_line": e_line,
            "source_code": snippet,
        }
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except FileNotFoundError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err


@app.get("/api/search")
def search_nodes_endpoint(
    q: str = Query(..., min_length=1),
    kind: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    hybrid: bool = Query(default=False, description="Use 4-stream hybrid RRF search"),
    with_docs: bool = Query(default=False, description="Include matching documentation chunks"),
):
    """Search code symbols and endpoints by name, qualified name, or lexical query."""
    doc_payload: list[dict[str, Any]] = []
    active_root = (
        Path(os.environ["VIBETRACE_PROJECT_ROOT"]).resolve()
        if os.environ.get("VIBETRACE_PROJECT_ROOT")
        else Path(project_root)
    )
    if with_docs:
        try:
            from vibetrace.docs.service import DocSearchService

            doc_hits = DocSearchService.search(
                query=q,
                project_root=active_root,
                scope="local",
                limit=5,
            )
            doc_payload = [d.model_dump() for d in doc_hits]
        except Exception:
            doc_payload = []

    with db.connection_scope():
        if hybrid:
            from vibetrace.indexer.embeddings import EmbeddingEngine
            from vibetrace.services.hybrid_search import hybrid_search

            engine = EmbeddingEngine(project_root=Path(project_root))
            results = hybrid_search(
                db,
                q,
                limit=limit,
                offset=offset,
                embedding_engine=engine,
            )
            if kind:
                results = [r for r in results if r.kind == kind]
            code_data = [r.model_dump() for r in results]
            if with_docs:
                return {"code": code_data, "docs": doc_payload}
            return code_data

        fetch_limit = (limit + offset) if not kind else max((limit + offset) * 5, 50)
        ast_results = db.search_ast_exact_or_prefix(q, limit=fetch_limit)
        if kind:
            ast_results = [r for r in ast_results if r.get("kind") == kind]

        fts_results = db.search_lexical(q, limit=fetch_limit)
        if kind:
            fts_results = [r for r in fts_results if r.get("kind") == kind]

    seen_ids: set[str] = set()
    combined: list[dict[str, Any]] = []
    for r in ast_results + fts_results:
        if r["id"] not in seen_ids:
            seen_ids.add(r["id"])
            combined.append(r)

    code_slice = combined[offset : offset + limit]
    if with_docs:
        return {"code": code_slice, "docs": doc_payload}
    return code_slice


@app.get("/api/search/signature")
def search_signature_endpoint(
    pattern: str = Query(..., min_length=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Search function signatures matching a SQL LIKE pattern or substring."""
    return db.search_by_signature_pattern(pattern, limit=limit, offset=offset)


@app.post("/api/agent-focus")
async def post_agent_focus(payload: AgentFocusPayload):
    """Broadcast live AI agent activity to connected Map Room WebSocket clients."""
    await manager.broadcast(payload.model_dump_json())
    return {"status": "broadcast", "clients": len(manager.active_connections)}


@app.get("/api/impact")
def get_impact_endpoint(file_path: str = Query(..., min_length=1)):
    """Compute 3-level blast radius impact analysis for a file."""
    norm_path = normalize_path(file_path, Path(project_root))
    with db.connection_scope():
        if db.get_file_hash(norm_path) is None and not db.get_nodes_in_file(norm_path):
            raise HTTPException(status_code=404, detail=f"File not indexed: '{file_path}'")
        total_impact, impacts_by_level = compute_impact_analysis(db, norm_path)
    return {
        "file_path": norm_path,
        "total_impact": total_impact,
        "levels": impacts_by_level,
    }


@app.get("/api/slice")
def get_slice_endpoint(
    symbol: str = Query(..., min_length=1),
    file_path: str | None = Query(default=None),
    no_callees: bool = Query(default=False),
):
    """Retrieve surgical source code slice and callee contracts for a symbol."""
    norm_file = normalize_path(file_path, Path(project_root)) if file_path else None
    res = get_code_slice(
        db, Path(project_root), symbol, file_path=norm_file, include_callees=not no_callees
    )
    if not res.found:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not found")
    return res.model_dump()


@app.get("/api/references")
def get_references_endpoint(
    symbol: str = Query(..., min_length=1),
    file_path: str | None = Query(default=None),
    kind: str | None = Query(default=None),
):
    """Find all incoming calls, references, inheritance, or implementations to a symbol."""
    norm_file = normalize_path(file_path, Path(project_root)) if file_path else None
    clean_symbol = symbol.strip().removesuffix("()")
    found, targets, summaries = find_symbol_references(
        db, clean_symbol, file_path=norm_file, kind=kind
    )
    if not found:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not found in index")

    total_refs = sum(len(s["references"]) for s in summaries)
    return {
        "symbol": clean_symbol,
        "target_count": len(targets),
        "total_references": total_refs,
        "targets": summaries,
    }


@app.get("/api/vibe/guard")
def get_vibe_guard_endpoint(
    symbol: str = Query(default=""),
    file_path: str | None = Query(default=None),
    staged: bool = Query(default=False),
    strict: bool = Query(default=False),
):
    """Pre-flight caller inspection to verify blast radius before editing code."""
    from vibetrace.services.caller_guard import CallerGuardService

    active_root = Path(os.environ.get("VIBETRACE_PROJECT_ROOT", project_root))
    if staged:
        reports = CallerGuardService.get_staged_caller_guard(db, active_root)
        serialized = [r.model_dump() for r in reports]
        if strict:
            violation = any(r.total_callers > 0 for r in reports)
            return {"staged": True, "strict": True, "violation": violation, "reports": serialized}
        return serialized

    if not symbol:
        raise HTTPException(
            status_code=422, detail="Symbol parameter is required when staged=False"
        )

    norm_file = normalize_path(file_path, active_root) if file_path else None
    report = CallerGuardService.get_caller_guard(
        db, active_root, symbol_name=symbol, file_path=norm_file
    )
    if not report.found:
        raise HTTPException(status_code=404, detail=report.safety_advisory)
    return report.model_dump()


@app.get("/api/vibe/bundle")
def get_vibe_bundle_endpoint(
    intent: str = Query(..., min_length=1),
    symbol: str | None = Query(default=None),
    budget: int = Query(default=1500, ge=200, le=8000),
):
    """Assemble one-shot task context packed with docs, code slice, caller guard, and tests."""
    from vibetrace.services.vibe_bundle import VibeBundleService

    active_root = Path(os.environ.get("VIBETRACE_PROJECT_ROOT", project_root))
    bundle = VibeBundleService.assemble_bundle(
        db=db,
        root=active_root,
        intent=intent,
        target_symbol=symbol,
        token_budget=budget,
    )
    return bundle.model_dump()


@app.get("/api/dependencies")
def get_dependencies_endpoint(
    file_path: str = Query(..., min_length=1),
    reverse: bool = Query(default=False),
):
    """Categorize file dependencies into internal, third-party, and standard library."""
    norm_path = normalize_path(file_path, Path(project_root))
    with db.connection_scope():
        if db.get_file_hash(norm_path) is None and not db.get_nodes_in_file(norm_path):
            raise HTTPException(status_code=404, detail=f"File not indexed: '{file_path}'")
        analysis = analyze_file_dependencies(db, norm_path)
    counts = {
        "internal": len(analysis["internal"]),
        "third_party": len(analysis["third_party"]),
        "stdlib": len(analysis["stdlib"]),
        "dependents": len(analysis["dependents"]),
        "circular": len(analysis["circular"]),
        "total": (
            len(analysis["internal"]) + len(analysis["third_party"]) + len(analysis["stdlib"])
        ),
    }
    if reverse:
        return {
            "file_path": norm_path,
            "reverse": True,
            "counts": counts,
            "dependents": analysis["dependents"],
            "circular": analysis["circular"],
        }
    return {
        "file_path": norm_path,
        "counts": counts,
        **analysis,
    }


@app.get("/api/summary")
def get_summary_endpoint(
    file_path: str = Query(default=".", min_length=1),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    budget: int | None = Query(default=None, ge=50, le=32000),
):
    """Get structural outline of a file or a token-budgeted repo map."""
    with db.connection_scope():
        if budget is not None:
            from vibetrace.services.repo_map_service import RepoMapService

            res = RepoMapService.generate_budgeted_repo_map(
                db, scope_path=file_path, budget_tokens=budget, project_root=Path(project_root)
            )
            return {
                "scope": file_path,
                **res,
            }

        norm_path = normalize_path(file_path, Path(project_root))
        if db.get_file_hash(norm_path) is None and not db.get_nodes_in_file(norm_path):
            raise HTTPException(status_code=404, detail=f"File not indexed: '{file_path}'")
        total, rows = db.get_file_structure(norm_path, limit, offset)
    return {
        "file_path": norm_path,
        "total": total,
        "nodes": rows,
    }


@app.post("/api/reindex")
def post_reindex_endpoint(payload: ReindexPayload | None = None):
    """Reindex the workspace or a single file on demand."""
    from vibetrace.services.reindex_service import ReindexService

    eff_payload = payload or ReindexPayload()
    try:
        return ReindexService.execute_reindex(
            db=db,
            project_root=Path(project_root),
            file_path=eff_payload.file_path,
            force=eff_payload.force,
            embed=eff_payload.embed,
            docs=eff_payload.docs,
            verbose=eff_payload.verbose,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/review")
def get_unified_review_endpoint(
    scope: str = Query(default="changed", description="changed or full"),
    check_dependencies: bool = Query(default=False),
    min_coverage: float | None = Query(default=None),
    enforce_coverage: bool = Query(default=False),
):
    """Run unified 1-call code review combining Security/Taint, Split Audit, and Caller Guard."""
    from vibetrace.services.review_service import run_unified_review

    root = Path(os.environ.get("VIBETRACE_PROJECT_ROOT", project_root)).resolve()
    report = run_unified_review(
        db=db,
        project_root=root,
        scope=scope,
        check_dependencies=check_dependencies,
        min_coverage=min_coverage,
        enforce_coverage=enforce_coverage or (min_coverage is not None),
    )
    return report.model_dump()


@app.get("/api/skill")
def get_skill_endpoint():
    """Inspect whether the vibetrace-navigator skill is installed in the project."""
    root = Path(os.environ.get("VIBETRACE_PROJECT_ROOT", project_root)).resolve()
    local_skill = root / ".agents" / "skills" / "vibetrace-navigator" / "SKILL.md"
    claude_skill = root / ".claude" / "skills" / "vibetrace-navigator" / "SKILL.md"
    home = Path.home()
    global_skill = home / ".gemini" / "antigravity" / "skills" / "vibetrace-navigator" / "SKILL.md"
    return {
        "installed": local_skill.exists() or claude_skill.exists(),
        "paths": {
            "agents": str(local_skill) if local_skill.exists() else None,
            "claude": str(claude_skill) if claude_skill.exists() else None,
            "global": str(global_skill) if global_skill.exists() else None,
        },
    }


@app.post("/api/skill")
def post_skill_endpoint(payload: SkillInstallPayload):
    """Install or synchronize the vibetrace-navigator skill for AI agents."""
    from vibetrace.skill_installer import install_skill

    root = Path(os.environ.get("VIBETRACE_PROJECT_ROOT", project_root)).resolve()
    paths = install_skill(root, global_install=payload.global_install)
    return {
        "status": "ok",
        "installed_paths": [str(p) for p in paths],
        "global": payload.global_install,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    origin = websocket.headers.get("origin")
    if origin and not _is_allowed_origin(origin):
        await websocket.close(code=1008)
        return
    expected_token = get_api_token()
    auth_header = websocket.headers.get("authorization", "")
    accepted_subprotocol: str | None = None
    provided = ""
    if auth_header.lower().startswith("bearer "):
        provided = auth_header[7:].strip()
    else:
        raw_protocols = websocket.headers.get("sec-websocket-protocol", "")
        protocols = [p.strip() for p in raw_protocols.split(",") if p.strip()]
        if len(protocols) >= 2 and protocols[0] == "vibetrace-auth":
            accepted_subprotocol = "vibetrace-auth"
            provided = protocols[1]
        else:
            provided = websocket.query_params.get("token", "")
    token_valid = bool(provided) and hmac.compare_digest(provided, expected_token)
    cookie_valid = _is_valid_session_cookie(websocket.cookies.get(_SESSION_COOKIE_NAME))
    if not (token_valid or cookie_valid):
        await websocket.close(code=1008)
        return
    await manager.connect(websocket, subprotocol=accepted_subprotocol)
    try:
        while True:
            await websocket.receive_text()
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        manager.disconnect(websocket)


# Mount static frontend if built (src/web/dist)
web_dist = Path(__file__).resolve().parent.parent / "web" / "dist"
if not web_dist.exists():
    web_dist = Path(__file__).resolve().parent.parent.parent / "src" / "web" / "dist"

if web_dist.exists() and (web_dist / "index.html").exists():

    @app.get("/", response_class=HTMLResponse)
    def index_web_app(request: Request, token: str | None = Query(default=None)):
        if token is not None:
            if not _authenticate_bootstrap_token(token):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or expired bootstrap token"},
                    headers={"Cache-Control": "no-store"},
                )
            return _bootstrap_redirect_response(request)
        raw_html = (web_dist / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(
            content=raw_html,
            headers={"Cache-Control": "no-store"},
        )

    app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="static_web")
else:

    @app.get("/", response_class=HTMLResponse)
    def index_fallback(request: Request, token: str | None = Query(default=None)):
        if token is not None:
            if not _authenticate_bootstrap_token(token):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or expired bootstrap token"},
                    headers={"Cache-Control": "no-store"},
                )
            return _bootstrap_redirect_response(request)
        return HTMLResponse(
            content=(
                "<!DOCTYPE html><html><head><title>VibeTrace Map Room</title></head>"
                "<body style='font-family: sans-serif; background: #0f172a; "
                "color: #f8fafc; padding: 2rem;'><h1>VibeTrace API Running</h1>"
                "<p>The Map Room Web UI is not built yet.</p>"
                "<pre style='background: #1e293b; padding: 1rem; border-radius: 8px;'>"
                "bun run --cwd src/web dev</pre></body></html>"
            ),
            headers={"Cache-Control": "no-store"},
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
