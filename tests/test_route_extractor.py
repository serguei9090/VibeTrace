"""Tests for web framework route extractor and Endpoint node synthesis."""

from pathlib import Path

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.main import reindex_all
from vibetrace.services.graph_service import trace_execution_path


def _create_route_test_project(tmp_path: Path) -> IndexerDB:
    pkg = tmp_path / "app"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")

    (pkg / "db_layer.py").write_text(
        "def query_db() -> list[str]:\n    return ['item1', 'item2']\n",
        encoding="utf-8",
    )

    (pkg / "api.py").write_text(
        "from .db_layer import query_db\n\n"
        "@app.get('/items')\n"
        "def get_items() -> list[str]:\n"
        '    """Fetch items endpoint."""\n'
        "    return query_db()\n\n"
        "@router.post('/items')\n"
        "def create_item(payload: dict) -> bool:\n"
        "    return True\n\n"
        "@app.route('/login', methods=['GET', 'POST'])\n"
        "def handle_login() -> str:\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )

    ctx_dir = tmp_path / "vibetrace_context"
    ctx_dir.mkdir()
    db = IndexerDB(str(ctx_dir / "vibetrace.db"))
    reindex_all(db, str(tmp_path), verbose=False)
    return db


def test_fastapi_and_flask_route_extraction(tmp_path: Path) -> None:
    """Route extractor should synthesize Endpoint nodes and connect them via 'routes' edges."""
    db = _create_route_test_project(tmp_path)

    # 1. FastAPI GET /items
    get_ep = db.find_nodes_by_name("GET /items")
    assert len(get_ep) == 1
    assert get_ep[0]["kind"] == "endpoint"
    assert get_ep[0]["signature"] == "GET /items"

    # Outgoing callee from GET /items should be get_items via 'routes'
    callees = db.get_neighbors(get_ep[0]["id"], "down")
    callee_names = [c["name"] for c in callees]
    assert "get_items" in callee_names
    route_rel = next(c for c in callees if c["name"] == "get_items")
    assert route_rel["relation_type"] == "routes"

    # 2. FastAPI POST /items
    post_ep = db.find_nodes_by_name("POST /items")
    assert len(post_ep) == 1
    assert post_ep[0]["kind"] == "endpoint"

    # 3. Flask GET /login and POST /login
    login_get = db.find_nodes_by_name("GET /login")
    login_post = db.find_nodes_by_name("POST /login")
    assert len(login_get) == 1
    assert len(login_post) == 1


def test_tracepath_from_endpoint_to_database(tmp_path: Path) -> None:
    """Bidirectional BFS should trace from external HTTP route down to database function."""
    db = _create_route_test_project(tmp_path)

    # Trace: "GET /items" -> "get_items" -> "query_db"
    trace = trace_execution_path(db, "GET /items", "query_db", max_depth=5)
    assert trace.found is True
    assert len(trace.hops) == 2

    hop1, hop2 = trace.hops
    assert hop1.from_node.name == "GET /items"
    assert hop1.to_node.name == "get_items"
    assert hop1.relation_type == "routes"

    assert hop2.from_node.name == "get_items"
    assert hop2.to_node.name == "query_db"
    assert hop2.relation_type == "calls"


def test_fastapi_router_prefix_extraction(tmp_path: Path) -> None:
    """Route extractor should prepend router prefix when defined via APIRouter(prefix=...)."""
    pkg = tmp_path / "app"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "users.py").write_text(
        "from fastapi import APIRouter\n\n"
        "router = APIRouter(prefix='/api/v1')\n\n"
        "@router.get('/users')\n"
        "def list_users():\n"
        "    return []\n",
        encoding="utf-8",
    )
    ctx_dir = tmp_path / "vibetrace_context"
    ctx_dir.mkdir()
    db = IndexerDB(str(ctx_dir / "vibetrace.db"))
    reindex_all(db, str(tmp_path), verbose=False)

    users_ep = db.find_nodes_by_name("GET /api/v1/users")
    assert len(users_ep) == 1
    assert users_ep[0]["kind"] == "endpoint"


def test_fastapi_router_camelcase_prefix_extraction(tmp_path: Path) -> None:
    """Route extractor should handle camelCase APIRouter variable names."""
    pkg = tmp_path / "app"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "billing.py").write_text(
        "from fastapi import APIRouter\n\n"
        "billingRouter = APIRouter(prefix='/api/v2')\n\n"
        "@billingRouter.post('/charge')\n"
        "def process_charge():\n"
        "    return {'status': 'ok'}\n",
        encoding="utf-8",
    )
    ctx_dir = tmp_path / "vibetrace_context"
    ctx_dir.mkdir()
    db = IndexerDB(str(ctx_dir / "vibetrace.db"))
    reindex_all(db, str(tmp_path), verbose=False)

    charge_ep = db.find_nodes_by_name("POST /api/v2/charge")
    assert len(charge_ep) == 1
    assert charge_ep[0]["kind"] == "endpoint"


def test_enterprise_spring_and_aspnet_route_enhancements() -> None:
    """Verify Spring ANY fallback and ASP.NET sibling [Route]/[HttpGet] combination."""
    from vibetrace.indexer.db import Node as DBNode
    from vibetrace.indexer.parsers.route_extractor import (
        extract_enterprise_class_prefix,
        extract_enterprise_routes,
    )

    dummy_handler = DBNode(
        id="file.cs::OrderController.Search",
        name="Search",
        qualified_name="OrderController.Search",
        parent_id="file.cs::OrderController",
        kind="method",
        file_path="file.cs",
        start_line=10,
        end_line=20,
    )

    def mock_id(fp: str, name: str, kind: str) -> str:
        return f"{fp}::{name}"

    # 1. Spring prefix normalization without leading slash
    spring_prefix = extract_enterprise_class_prefix(
        ['@RequestMapping("api/orders")'], "OrderController"
    )
    assert spring_prefix == "/api/orders"

    # 2. Spring @RequestMapping without explicit method maps to ANY
    nodes_any, _ = extract_enterprise_routes(
        ['@RequestMapping("/search")'],
        dummy_handler,
        "OrderController.java",
        mock_id,
        class_prefix="/api/orders",
    )
    assert len(nodes_any) == 1
    assert nodes_any[0].name == "ANY /api/orders/search"

    # 3. Spring @RequestMapping with explicit method=RequestMethod.POST
    nodes_post, _ = extract_enterprise_routes(
        ['@RequestMapping(value = "/create", method = RequestMethod.POST)'],
        dummy_handler,
        "OrderController.java",
        mock_id,
        class_prefix="/api/orders",
    )
    assert len(nodes_post) == 1
    assert nodes_post[0].name == "POST /api/orders/create"

    # 4. ASP.NET combined [Route("details/{id}")] and [HttpGet]
    nodes_csharp, _ = extract_enterprise_routes(
        ['[Route("details/{id}")]', "[HttpGet]"],
        dummy_handler,
        "OrderController.cs",
        mock_id,
        class_prefix="/api/orders",
    )
    assert len(nodes_csharp) == 1
    assert nodes_csharp[0].name == "GET /api/orders/details/{id}"

    # 5. ASP.NET standalone [Route("ping")] without HTTP verb maps to ANY
    nodes_csharp_standalone, _ = extract_enterprise_routes(
        ['[Route("ping")]'],
        dummy_handler,
        "OrderController.cs",
        mock_id,
        class_prefix="/api/orders",
    )
    assert len(nodes_csharp_standalone) == 1
    assert nodes_csharp_standalone[0].name == "ANY /api/orders/ping"


def test_extract_python_router_prefixes_typed_and_case_insensitive() -> None:
    """Verify typed assignments, qualified calls, and case-insensitive matching for str/bytes."""
    from vibetrace.indexer.parsers.route_extractor import extract_python_router_prefixes

    code = (
        "import fastapi\n"
        "import flask\n"
        "userRouter: fastapi.APIRouter = fastapi.apirouter(tags=['u'], PREFIX='/api/v1/users')\n"
        "admin_bp: flask.Blueprint = flask.BLUEPRINT('admin', __name__, URL_PREFIX='/admin')\n"
    )
    expected = {"userrouter": "/api/v1/users", "admin_bp": "/admin"}

    assert extract_python_router_prefixes(code) == expected
    assert extract_python_router_prefixes(code.encode("utf-8")) == expected


def test_extract_python_router_prefixes_skips_files_without_routers() -> None:
    """Verify files without APIRouter( or Blueprint( short-circuit for both str and bytes."""
    from vibetrace.indexer.parsers.route_extractor import extract_python_router_prefixes

    plain_code = "x: dict[str, list[int]] = {'a': [1, 2]}\n# mentions APIRouter and Blueprint\n"
    assert extract_python_router_prefixes(plain_code) == {}
    assert extract_python_router_prefixes(plain_code.encode("utf-8")) == {}
    assert extract_python_router_prefixes(b"") == {}
    assert extract_python_router_prefixes("") == {}
    # Invalid UTF-8 without router calls should short-circuit before decoding
    assert extract_python_router_prefixes(b"\xff\xfe\xfd x: int = 1\n") == {}


def test_extract_python_router_prefixes_inline_strings_and_precedence() -> None:
    """Verify inline declarations inside quoted strings and Blueprint-after-APIRouter precedence."""
    from vibetrace.indexer.parsers.route_extractor import (
        API_ROUTER_RE,
        BLUEPRINT_RE,
        extract_python_router_prefixes,
    )

    inline_code = (
        "snippet = \"router = APIRouter(prefix='/api/v1')\"\n"
        "other = \"bp = Blueprint('bp', __name__, url_prefix='/legacy')\"\n"
    )
    assert extract_python_router_prefixes(inline_code) == {
        "router": "/api/v1",
        "bp": "/legacy",
    }

    # Blueprint updates must still apply after APIRouter updates even when declared earlier
    precedence_code = (
        "shared = Blueprint('shared', __name__, url_prefix='/from-bp')\n"
        "shared = APIRouter(prefix='/from-router')\n"
    )
    assert extract_python_router_prefixes(precedence_code) == {"shared": "/from-bp"}

    # Direct regex invocation must not match across newline boundaries
    multiline_non_match = "router\n = APIRouter(prefix='/api/v1')\n"
    assert API_ROUTER_RE.findall(multiline_non_match) == []
    multiline_bp_non_match = "bp\n = Blueprint('bp', __name__, url_prefix='/v1')\n"
    assert BLUEPRINT_RE.findall(multiline_bp_non_match) == []


def test_extract_python_router_prefixes_large_typed_fixture_fast() -> None:
    """Verify large type-annotated Python files scan quickly without regex backtracking."""
    import time

    from vibetrace.indexer.parsers.route_extractor import extract_python_router_prefixes

    typed_lines = [
        f"field_{i}: dict[str, tuple[int, str, list[float]]] = {{'k_{i}': (1, 'v', [1.0])}}"
        for i in range(4000)
    ]
    no_router_src = "\n".join(typed_lines).encode("utf-8")
    with_router_src = (
        "\n".join(typed_lines)
        + "\nrouter: APIRouter = APIRouter(prefix='/api/v3')\n"
        + "bp: Blueprint = Blueprint('bp', __name__, url_prefix='/bp')\n"
    ).encode("utf-8")

    t0 = time.perf_counter()
    assert extract_python_router_prefixes(no_router_src) == {}
    t_no_router = time.perf_counter() - t0

    t1 = time.perf_counter()
    assert extract_python_router_prefixes(with_router_src) == {
        "router": "/api/v3",
        "bp": "/bp",
    }
    t_with_router = time.perf_counter() - t1

    assert t_no_router < 0.25, f"Unguarded scan regression: {t_no_router:.3f}s"
    assert t_with_router < 0.25, f"Line-filtered scan regression: {t_with_router:.3f}s"
