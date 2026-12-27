"""Route pattern extractor for Python (FastAPI/Flask) and JS/TS (Express/Next.js)."""

from __future__ import annotations

import re
from typing import Any

from vibetrace.indexer.db import Edge
from vibetrace.indexer.db import Node as DBNode

# Matches @app.get("/path"), @router.post('/path', ...), @api_router.delete(...)
# Constrained to router-like variables or explicit router_prefixes
FASTAPI_ROUTE_RE = re.compile(
    r"@(?:\w+\.)?(\w*(?:app|router|bp|blueprint|server|api)\w*)\."
    r"(get|post|put|delete|patch|options|head)\s*\(\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)

# Matches @app.route("/path", methods=["GET", "POST"])
FLASK_ROUTE_RE = re.compile(
    r"@(?:\w+\.)?(app|bp|blueprint|\w+)\.route\s*\(\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
FLASK_METHODS_RE = re.compile(r"methods\s*=\s*[\[\(](.*?)[\]\)]", re.IGNORECASE | re.DOTALL)

# Matches APIRouter(prefix="/...") and Blueprint(..., url_prefix="/...")
API_ROUTER_RE = re.compile(
    r"\b(\w+)(?:[^\S\n]*:[^=\n]+)?[^\S\n]*=[^\S\n]*(?:fastapi\.)?"
    r"APIRouter\([^\n)]*prefix[^\S\n]*=[^\S\n]*[\"']([^\"']+)[\"']",  # nosec: S8786 ReDoS linear scan
    re.IGNORECASE,
)
BLUEPRINT_RE = re.compile(
    r"\b(\w+)(?:[^\S\n]*:[^=\n]+)?[^\S\n]*=[^\S\n]*(?:flask\.)?"
    r"Blueprint\([^\n)]*url_prefix[^\S\n]*=[^\S\n]*[\"']([^\"']+)[\"']",  # nosec: S8786 ReDoS linear scan
    re.IGNORECASE,
)

# Matches @router.api_route("/path", methods=["GET", "POST"]) or @app.api_route("/path")
API_ROUTE_RE = re.compile(
    r"@(?:\w+\.)?(\w+)\.api_route\s*\(\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)

# Java Spring Boot route annotations
SPRING_MAPPING_RE = re.compile(
    r"@(?:\w+\.)?(Get|Post|Put|Delete|Patch)Mapping"
    r"(?:\s*\([^)]*?(?:(?:value|path)\s*=\s*)?[\"']([^\"']*)[\"'][^)]*\)|\s*\(\s*\))?",
    re.IGNORECASE,
)
SPRING_REQUEST_MAPPING_RE = re.compile(
    r"@(?:\w+\.)?RequestMapping"
    r"(?:\s*\([^)]*?(?:(?:value|path)\s*=\s*)?[\"']([^\"']*)[\"'][^)]*\)|\s*\(\s*\))?",
    re.IGNORECASE,
)

# C# ASP.NET Core route attributes
CSHARP_HTTP_RE = re.compile(
    r"\[\s*Http(Get|Post|Put|Delete|Patch|Head|Options)(?:Attribute)?"
    r"(?:\s*\(\s*(?:(?:template|name)\s*=\s*)?[\"']([^\"']*)[\"']\s*\)|\s*\(\s*\))?\s*\]",
    re.IGNORECASE,
)
CSHARP_ROUTE_RE = re.compile(
    r"\[\s*Route(?:Attribute)?"
    r"\s*\(\s*(?:(?:template|name)\s*=\s*)?[\"']([^\"']+)[\"']\s*\)\s*\]",
    re.IGNORECASE,
)


def extract_python_router_prefixes(source: str | bytes) -> dict[str, str]:
    """Extract router/blueprint variable prefixes from Python code (case-insensitive keys)."""
    if isinstance(source, bytes):
        lowered_bytes = source.lower()
        has_apirouter = b"apirouter(" in lowered_bytes
        has_blueprint = b"blueprint(" in lowered_bytes
        if not has_apirouter and not has_blueprint:
            return {}
        text = source.decode("utf-8", errors="replace")
    else:
        lowered_str = source.lower()
        has_apirouter = "apirouter(" in lowered_str
        has_blueprint = "blueprint(" in lowered_str
        if not has_apirouter and not has_blueprint:
            return {}
        text = source

    prefixes: dict[str, str] = {}
    lines = text.splitlines()
    if has_apirouter:
        for line in lines:
            if "apirouter(" in line.lower():
                for var, prefix in API_ROUTER_RE.findall(line):
                    prefixes[var.lower()] = prefix
    if has_blueprint:
        for line in lines:
            if "blueprint(" in line.lower():
                for var, prefix in BLUEPRINT_RE.findall(line):
                    prefixes[var.lower()] = prefix
    return prefixes


def extract_python_routes(
    decorators: list[str] | None,
    handler_node: DBNode,
    file_path: str,
    node_id_fn: Any,
    router_prefixes: dict[str, str] | None = None,
) -> tuple[list[DBNode], list[Edge]]:
    """Extract synthetic Endpoint nodes and 'routes' edges from Python route decorators."""
    if not decorators:
        return [], []

    endpoint_nodes: list[DBNode] = []
    route_edges: list[Edge] = []

    for dec in decorators:
        # 1. FastAPI / Starlette
        m_fastapi = FASTAPI_ROUTE_RE.search(dec)
        if m_fastapi:
            router_var = m_fastapi.group(1).lower()
            method = m_fastapi.group(2).upper()
            route_path = m_fastapi.group(3)

            if router_prefixes and router_var in router_prefixes:
                pfx = router_prefixes[router_var].rstrip("/")
                sub_path = route_path.lstrip("/")
                route_path = f"{pfx}/{sub_path}" if pfx else f"/{sub_path}"

            endpoint_name = f"{method} {route_path}"
            endpoint_id = node_id_fn("__endpoint__", endpoint_name, kind="endpoint")

            node = DBNode(
                id=endpoint_id,
                name=endpoint_name,
                qualified_name=endpoint_name,
                parent_id=handler_node.parent_id,
                kind="endpoint",
                file_path=file_path,
                start_line=handler_node.start_line,
                end_line=handler_node.start_line,
                signature=f"{method} {route_path}",
                docstring=handler_node.docstring,
                decorators=[dec],
                visibility="public",
            )
            edge = Edge(
                from_node_id=endpoint_id,
                to_node_id=handler_node.id,
                relation_type="routes",
                call_line=handler_node.start_line,
            )
            endpoint_nodes.append(node)
            route_edges.append(edge)
            continue

        # 2. FastAPI generic api_route: @router.api_route("/path", methods=["GET", "POST"])
        m_api_route = API_ROUTE_RE.search(dec)
        if m_api_route:
            router_var = m_api_route.group(1).lower()
            route_path = m_api_route.group(2)
            if router_prefixes and router_var in router_prefixes:
                pfx = router_prefixes[router_var].rstrip("/")
                sub_path = route_path.lstrip("/")
                route_path = f"{pfx}/{sub_path}" if pfx else f"/{sub_path}"
            methods = ["GET"]
            m_methods = FLASK_METHODS_RE.search(dec)
            if m_methods:
                parsed_methods = re.findall(r"[\"']([A-Za-z]+)[\"']", m_methods.group(1))
                if parsed_methods:
                    methods = [m.upper() for m in parsed_methods]

            for method in methods:
                endpoint_name = f"{method} {route_path}"
                endpoint_id = node_id_fn("__endpoint__", endpoint_name, kind="endpoint")
                node = DBNode(
                    id=endpoint_id,
                    name=endpoint_name,
                    qualified_name=endpoint_name,
                    parent_id=handler_node.parent_id,
                    kind="endpoint",
                    file_path=file_path,
                    start_line=handler_node.start_line,
                    end_line=handler_node.start_line,
                    signature=f"{method} {route_path}",
                    docstring=handler_node.docstring,
                    decorators=[dec],
                    visibility="public",
                )
                edge = Edge(
                    from_node_id=endpoint_id,
                    to_node_id=handler_node.id,
                    relation_type="routes",
                    call_line=handler_node.start_line,
                )
                endpoint_nodes.append(node)
                route_edges.append(edge)
            continue

        # 3. Flask
        m_flask = FLASK_ROUTE_RE.search(dec)
        if m_flask:
            bp_var = m_flask.group(1).lower()
            route_path = m_flask.group(2)
            if router_prefixes and bp_var in router_prefixes:
                pfx = router_prefixes[bp_var].rstrip("/")
                sub_path = route_path.lstrip("/")
                route_path = f"{pfx}/{sub_path}" if pfx else f"/{sub_path}"
            methods = ["GET"]
            m_methods = FLASK_METHODS_RE.search(dec)
            if m_methods:
                parsed_methods = re.findall(r"[\"']([A-Za-z]+)[\"']", m_methods.group(1))
                if parsed_methods:
                    methods = [m.upper() for m in parsed_methods]

            for method in methods:
                endpoint_name = f"{method} {route_path}"
                endpoint_id = node_id_fn("__endpoint__", endpoint_name, kind="endpoint")

                node = DBNode(
                    id=endpoint_id,
                    name=endpoint_name,
                    qualified_name=endpoint_name,
                    parent_id=handler_node.parent_id,
                    kind="endpoint",
                    file_path=file_path,
                    start_line=handler_node.start_line,
                    end_line=handler_node.start_line,
                    signature=f"{method} {route_path}",
                    docstring=handler_node.docstring,
                    decorators=[dec],
                    visibility="public",
                )
                edge = Edge(
                    from_node_id=endpoint_id,
                    to_node_id=handler_node.id,
                    relation_type="routes",
                    call_line=handler_node.start_line,
                )
                endpoint_nodes.append(node)
                route_edges.append(edge)

    return endpoint_nodes, route_edges


def extract_js_endpoint_route(
    node: Any,
    called_name: str,
    args: list[Any],
    parent_id: str,
    file_path: str,
    file_module_id: str,
    get_text_fn: Any,
    get_id_fn: Any,
    create_node_fn: Any,
    create_edge_fn: Any,
    resolve_call_target_fn: Any,
    ctx: Any,
    nodes: list[DBNode],
    edges: list[Edge],
) -> None:
    """Extract clientside or backend API requests/routes in JS/TS AST."""
    if not args:
        return
    first_arg = args[0]
    if getattr(first_arg, "type", "") not in ("string", "template_string"):
        if getattr(first_arg, "type", "") == "binary_expression":
            left = getattr(first_arg, "child_by_field_name", lambda _: None)("left")
            if getattr(left, "type", "") in ("string", "template_string"):
                first_arg = left
            else:
                return
        else:
            return

    raw_url = get_text_fn(first_arg).strip("'\"`")
    if not (raw_url.startswith("/") or "/api/" in raw_url):
        return

    lower_func = called_name.lower()
    fn_part = lower_func.split(".")[-1]

    # Explicit HTTP client method check or config argument method check
    method: str | None = None
    if fn_part in ("post", "put", "delete", "patch", "options", "head", "get"):
        method = fn_part.upper()
    elif len(args) > 1:
        # Check options/config argument (e.g. fetch(url, {method: 'POST'}), axios)
        opts_text = get_text_fn(args[1])
        if m_meth := re.search(r"""method\s*:\s*['"]([A-Za-z]+)['"]""", opts_text, re.IGNORECASE):
            method = m_meth.group(1).upper()

    if not method:
        method = "GET"

    endpoint_name = f"{method} {raw_url}"
    endpoint_id = get_id_fn("__endpoint__", endpoint_name, kind="endpoint")
    if not any(n.id == endpoint_id for n in nodes):
        nodes.append(
            create_node_fn(
                endpoint_id,
                endpoint_name,
                "endpoint",
                file_path,
                node,
                qualified_name=endpoint_name,
                parent_id=file_module_id,
            )
        )
    var_part = called_name.split(".")[0].lower()
    is_b_route = (
        var_part in ("app", "router", "server", "api")
        or "router" in var_part
        or "route" in var_part
    ) and len(args) >= 2
    h_arg = args[-1] if is_b_route else None
    if (
        h_arg
        and getattr(h_arg, "type", "") in ("identifier", "member_expression")
        and (h_id := resolve_call_target_fn(get_text_fn(h_arg), ctx))
    ):
        edges.append(create_edge_fn(endpoint_id, h_id, "routes", node=h_arg))
        edges.append(create_edge_fn(parent_id, endpoint_id, "defines", node=node))
    elif h_arg and getattr(h_arg, "type", "") in (
        "arrow_function",
        "function_expression",
        "function",
    ):
        h_line = h_arg.start_point[0] + 1
        h_id = get_id_fn(file_path, f"<anonymous:L{h_line}>")
        edges.append(create_edge_fn(endpoint_id, h_id, "routes", node=h_arg))
        edges.append(create_edge_fn(parent_id, endpoint_id, "defines", node=node))
    else:
        edges.append(create_edge_fn(parent_id, endpoint_id, "routes", node=node))


def extract_enterprise_class_prefix(
    annotations: list[str] | None, controller_name: str = ""
) -> str:
    """Extracts base route prefix from class-level Spring or ASP.NET annotations."""
    if not annotations:
        return ""
    for ann in annotations:
        # 1. Java Spring @RequestMapping("/api/orders")
        m_spring = SPRING_REQUEST_MAPPING_RE.search(ann)
        if m_spring:
            pfx = (m_spring.group(1) or "").strip()
            if pfx and not pfx.startswith("/"):
                pfx = "/" + pfx
            return pfx

        # 2. C# [Route("api/[controller]")]
        m_csharp = CSHARP_ROUTE_RE.search(ann)
        if m_csharp:
            prefix = m_csharp.group(1).strip()
            if controller_name and "[controller]" in prefix.lower():
                ctrl_clean = re.sub(
                    r"Controller$", "", controller_name, flags=re.IGNORECASE
                ).lower()
                prefix = re.sub(r"\[controller\]", ctrl_clean, prefix, flags=re.IGNORECASE)
            if prefix and not prefix.startswith("/"):
                prefix = "/" + prefix
            return prefix
    return ""


def extract_enterprise_routes(
    annotations: list[str] | None,
    handler_node: DBNode,
    file_path: str,
    node_id_fn: Any,
    class_prefix: str = "",
    controller_name: str = "",
) -> tuple[list[DBNode], list[Edge]]:
    """Extract synthetic Endpoint nodes and routes edges from Java Spring & C# annotations."""
    if not annotations:
        return [], []

    endpoint_nodes: list[DBNode] = []
    route_edges: list[Edge] = []

    def _format_route(method: str, subpath: str) -> str:
        clean_prefix = class_prefix.strip()
        if controller_name and "[controller]" in clean_prefix.lower():
            ctrl_clean = re.sub(r"Controller$", "", controller_name, flags=re.IGNORECASE).lower()
            clean_prefix = re.sub(r"\[controller\]", ctrl_clean, clean_prefix, flags=re.IGNORECASE)

        pfx = "/" + clean_prefix.strip("/") if clean_prefix else ""
        sub = subpath.strip()
        if sub and not sub.startswith("/"):
            sub = "/" + sub

        full_path = (pfx + sub) if (pfx or sub) else "/"
        return f"{method.upper()} {full_path}"

    # Check for ASP.NET method-level [Route("...")] template
    aspnet_method_route: str = ""
    for ann in annotations:
        if m_r := CSHARP_ROUTE_RE.search(ann):
            aspnet_method_route = m_r.group(1) or ""
            break

    for ann in annotations:
        method: str | None = None
        subpath: str = ""

        # 1. Java Spring @GetMapping, @PostMapping, etc.
        m_spring_map = SPRING_MAPPING_RE.search(ann)
        if m_spring_map:
            method = m_spring_map.group(1).upper()
            subpath = m_spring_map.group(2) or ""

        # 2. Java Spring @RequestMapping(method = ...)
        elif m_spring_req := SPRING_REQUEST_MAPPING_RE.search(ann):
            subpath = m_spring_req.group(1) or ""
            m_meth = re.search(r"method\s*=\s*RequestMethod\.([A-Za-z]+)", ann, re.IGNORECASE)
            if m_meth:
                method = m_meth.group(1).upper()
            else:
                method = "ANY"

        # 3. C# ASP.NET [HttpGet], [HttpPost], etc.
        elif m_csharp_http := CSHARP_HTTP_RE.search(ann):
            method = m_csharp_http.group(1).upper()
            # If [HttpGet("subpath")] has template, use it; else fallback to sibling [Route]
            subpath = m_csharp_http.group(2) or aspnet_method_route

        # 4. Standalone C# [Route("...")] without HTTP verb attribute
        # Only emits if no explicit HTTP verb attribute exists on this method
        elif m_csharp_route := CSHARP_ROUTE_RE.search(ann):
            has_http_verb = any(CSHARP_HTTP_RE.search(a) for a in annotations)
            if not has_http_verb:
                method = "ANY"
                subpath = m_csharp_route.group(1) or ""

        if method:
            endpoint_name = _format_route(method, subpath)
            endpoint_id = node_id_fn("__endpoint__", endpoint_name, kind="endpoint")
            node = DBNode(
                id=endpoint_id,
                name=endpoint_name,
                qualified_name=endpoint_name,
                parent_id=handler_node.parent_id,
                kind="endpoint",
                file_path=file_path,
                start_line=handler_node.start_line,
                end_line=handler_node.start_line,
                signature=endpoint_name,
                docstring=handler_node.docstring,
                decorators=[ann],
                visibility="public",
            )
            edge = Edge(
                from_node_id=endpoint_id,
                to_node_id=handler_node.id,
                relation_type="routes",
                call_line=handler_node.start_line,
            )
            endpoint_nodes.append(node)
            route_edges.append(edge)

    return endpoint_nodes, route_edges
