import argparse
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vibetrace import cli_commands, server_api
from vibetrace.server_api import app, get_api_token


def _auth_headers(token: str | None = None) -> dict[str, str]:
    tok = token if token is not None else get_api_token()
    return {"Authorization": f"Bearer {tok}"}


def test_unauthenticated_api_get_and_post_return_401_default_token(monkeypatch):
    """Auto-generated token blocks unauthenticated /api/* when VIBETRACE_API_TOKEN is unset."""
    monkeypatch.delenv("VIBETRACE_API_TOKEN", raising=False)
    client = TestClient(app, base_url="http://127.0.0.1")

    assert client.get("/api/hooks").status_code == 401
    assert client.get("/api/source", params={"file_path": "a.py"}).status_code == 401
    assert client.post("/api/hooks", json={"action": "uninstall"}).status_code == 401
    assert client.post("/api/skill", json={"global_install": False}).status_code == 401


def test_unauthenticated_api_get_returns_401_explicit_token(monkeypatch):
    """When VIBETRACE_API_TOKEN is explicitly set, GET and POST without Bearer token return 401."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    client = TestClient(app, base_url="http://127.0.0.1")

    assert client.get("/api/hooks").status_code == 401
    assert client.get("/api/source", params={"file_path": "a.py"}).status_code == 401
    assert (
        client.get("/api/hooks", headers={"Authorization": "Bearer wrong-token"}).status_code == 401
    )
    ok = client.get("/api/hooks", headers=_auth_headers("inert-test-token-value"))
    assert ok.status_code == 200


def test_host_header_validation_rejects_non_loopback(monkeypatch):
    """Non-loopback Host headers are rejected with HTTP 400 (anti-DNS-rebinding)."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    client = TestClient(app, base_url="http://127.0.0.1")

    bad_hosts = [
        "rebind.example:8000",
        "rebind.example",
        "127.0.0.1.evil.com:8000",
        "evil-localhost:8000",
        "localhost:notaport",
        "192.168.1.99:8000",
    ]
    for bad_host in bad_hosts:
        resp = client.get(
            "/api/hooks",
            headers={**_auth_headers("inert-test-token-value"), "Host": bad_host},
        )
        assert resp.status_code in (400, 403), (
            f"Expected 400/403 for Host={bad_host}, got {resp.status_code}"
        )

    # Loopback hosts with and without ports succeed
    good_hosts = (
        "localhost",
        "localhost:8000",
        "127.0.0.1",
        "127.0.0.1:8000",
        "[::1]",
        "[::1]:8000",
    )
    for good_host in good_hosts:
        resp = client.get(
            "/api/hooks",
            headers={**_auth_headers("inert-test-token-value"), "Host": good_host},
        )
        assert resp.status_code == 200, f"Expected 200 for Host={good_host}, got {resp.status_code}"


def test_explicit_bind_host_extends_allowed_hosts(monkeypatch):
    """Explicit VIBETRACE_BIND_HOST allows that bound interface while still blocking other hosts."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setenv("VIBETRACE_BIND_HOST", "192.168.1.50")
    client = TestClient(app, base_url="http://127.0.0.1")

    ok = client.get(
        "/api/hooks",
        headers={**_auth_headers("inert-test-token-value"), "Host": "192.168.1.50:8000"},
    )
    assert ok.status_code == 200

    blocked = client.get(
        "/api/hooks",
        headers={**_auth_headers("inert-test-token-value"), "Host": "rebind.example:8000"},
    )
    assert blocked.status_code in (400, 403)


def test_cross_origin_simple_post_hooks_blocked_and_creates_no_files(monkeypatch, tmp_path: Path):
    """Cross-origin simple POST /api/hooks returns 401/403 and creates no Git hook files."""
    monkeypatch.delenv("VIBETRACE_API_TOKEN", raising=False)
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    (tmp_path / ".git" / "hooks").mkdir(parents=True)

    client = TestClient(app, base_url="http://127.0.0.1")
    resp = client.post(
        "/api/hooks?action=install&provider=git",
        headers={
            "Origin": "http://untrusted.example",
            "Content-Type": "text/plain",
        },
        content="ignored",
    )
    assert resp.status_code in (401, 403)
    assert not (tmp_path / ".git" / "hooks" / "post-commit").exists()


def test_cross_origin_mutating_request_rejected_even_with_token(monkeypatch, tmp_path: Path):
    """Mutating /api/* requests with non-loopback Origin return 403 even with a valid token."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1")

    resp = client.post(
        "/api/hooks",
        headers={
            **_auth_headers("inert-test-token-value"),
            "Origin": "http://untrusted.example",
        },
        json={"action": "uninstall"},
    )
    assert resp.status_code == 403


def test_hooks_and_skill_require_json_body(monkeypatch, tmp_path: Path):
    """POST /api/hooks and POST /api/skill require JSON bodies instead of query-only POSTs."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1")
    headers = _auth_headers("inert-test-token-value")

    # Query-only text/plain POST rejected with 422
    resp_hooks_plain = client.post(
        "/api/hooks?action=uninstall",
        headers={**headers, "Content-Type": "text/plain"},
        content="",
    )
    assert resp_hooks_plain.status_code == 422

    resp_skill_plain = client.post(
        "/api/skill?global_install=false",
        headers={**headers, "Content-Type": "text/plain"},
        content="",
    )
    assert resp_skill_plain.status_code == 422

    # Valid JSON bodies succeed
    resp_hooks_json = client.post("/api/hooks", headers=headers, json={"action": "uninstall"})
    assert resp_hooks_json.status_code == 200
    assert resp_hooks_json.json()["action"] == "uninstall"

    resp_skill_json = client.post("/api/skill", headers=headers, json={"global_install": False})
    assert resp_skill_json.status_code == 200
    assert resp_skill_json.json()["status"] == "ok"


def test_root_html_accessible_without_auth_and_injects_token_meta(monkeypatch):
    """GET / remains accessible without Bearer auth and injects the session token meta tag."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    client = TestClient(app, base_url="http://127.0.0.1")

    resp = client.get("/")
    assert resp.status_code == 200
    assert '<meta name="vibetrace-api-token" content="inert-test-token-value" />' in resp.text
    assert resp.headers.get("cache-control") == "no-store"


def test_websocket_requires_token_and_loopback_origin(monkeypatch):
    """WebSocket /ws enforces Host, token (even when env unset), and loopback Origin."""
    monkeypatch.delenv("VIBETRACE_API_TOKEN", raising=False)
    client = TestClient(app, base_url="http://127.0.0.1")
    token = get_api_token()

    # Non-loopback Host rejected even with valid token
    with pytest.raises(WebSocketDisconnect) as exc_host:
        with client.websocket_connect(
            f"/ws?token={token}",
            headers={"Host": "rebind.example:8000"},
        ):
            pass
    assert exc_host.value.code == 1008

    # Missing token rejected
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws", headers={"Host": "127.0.0.1"}):
            pass
    assert exc_info.value.code == 1008

    # Untrusted origin rejected even with valid token
    with pytest.raises(WebSocketDisconnect) as exc_origin:
        with client.websocket_connect(
            f"/ws?token={token}",
            headers={"Host": "127.0.0.1", "Origin": "http://untrusted.example"},
        ):
            pass
    assert exc_origin.value.code == 1008

    # Valid token via query param succeeds
    with client.websocket_connect(f"/ws?token={token}", headers={"Host": "127.0.0.1"}):
        pass

    # Valid token via Authorization header succeeds
    with client.websocket_connect(
        "/ws",
        headers={"Host": "127.0.0.1", "Authorization": f"Bearer {token}"},
    ):
        pass

    # Valid token via Sec-WebSocket-Protocol subprotocol succeeds
    with client.websocket_connect(
        "/ws",
        subprotocols=["vibetrace-auth", token],
        headers={"Host": "127.0.0.1"},
    ):
        pass


def test_cmd_serve_generates_default_token_and_tracks_non_loopback_host(
    monkeypatch, tmp_path: Path
):
    """cmd_serve generates VIBETRACE_API_TOKEN when unset and records non-loopback bind host."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "")
    monkeypatch.setenv("VIBETRACE_BIND_HOST", "")
    monkeypatch.delenv("VIBETRACE_API_TOKEN", raising=False)
    monkeypatch.delenv("VIBETRACE_BIND_HOST", raising=False)

    captured_env: dict[str, str | None] = {}

    def _fake_uvicorn_run(app_str: str, host: str, port: int) -> None:
        import os

        captured_env["token"] = os.environ.get("VIBETRACE_API_TOKEN")
        captured_env["bind_host"] = os.environ.get("VIBETRACE_BIND_HOST")

    args = argparse.Namespace(host="192.168.1.50", port=8765, path=str(tmp_path), root=None)
    with patch("uvicorn.run", side_effect=_fake_uvicorn_run):
        rc = cli_commands.cmd_serve(args)

    assert rc == 0
    assert captured_env["token"] is not None
    assert len(captured_env["token"]) >= 32
    assert captured_env["bind_host"] == "192.168.1.50"


@pytest.mark.parametrize(
    "bad_image_tag",
    [
        "--output=/tmp/trivy_canary.sarif",
        "-c",
        " --output=/tmp/trivy_canary.sarif",
        "",
        "   ",
        "alpine:3.19 --output=/tmp/trivy_canary.sarif",
        "alpine:3.19\n--output=/tmp/trivy_canary.sarif",
        "repo/../secret:latest",
    ],
)
def test_security_audit_endpoint_rejects_invalid_image_tag(
    monkeypatch, tmp_path: Path, bad_image_tag: str
):
    """GET /api/security/audit rejects option-like or malformed image_tag without invoking Trivy."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1")

    with patch("vibetrace.security.adapters.trivy.subprocess.run") as mock_run:
        resp = client.get(
            "/api/security/audit",
            params={
                "image_tag": bad_image_tag,
                "skip_deps": "true",
                "no_taint": "true",
                "skip_semgrep": "true",
            },
            headers=_auth_headers("inert-test-token-value"),
        )

    assert resp.status_code in (400, 422)
    mock_run.assert_not_called()


@pytest.mark.parametrize(
    "valid_image_tag",
    [
        "alpine:3.19",
        "ghcr.io/org/app:v1.2",
        "localhost:5000/app:latest",
        "repo/app@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    ],
)
def test_security_audit_endpoint_accepts_valid_image_tag_and_uses_option_separator(
    monkeypatch, tmp_path: Path, valid_image_tag: str
):
    """GET /api/security/audit accepts valid OCI image tags and passes '--' before image_tag."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    monkeypatch.setattr("vibetrace.security.adapters.trivy.shutil.which", lambda cmd: "trivy")

    captured_cmds: list[list[str]] = []

    class _MockCompletedProcess:
        stdout = ""
        stderr = ""
        returncode = 0

    def _fake_run(cmd, *args, **kwargs):
        captured_cmds.append(list(cmd))
        return _MockCompletedProcess()

    monkeypatch.setattr("vibetrace.security.adapters.trivy.subprocess.run", _fake_run)
    client = TestClient(app, base_url="http://127.0.0.1")

    resp = client.get(
        "/api/security/audit",
        params={
            "image_tag": valid_image_tag,
            "skip_deps": "true",
            "no_taint": "true",
            "skip_semgrep": "true",
        },
        headers=_auth_headers("inert-test-token-value"),
    )

    assert resp.status_code == 200
    trivy_cmds = [cmd for cmd in captured_cmds if cmd and cmd[0] == "trivy"]
    assert len(trivy_cmds) == 1
    cmd = trivy_cmds[0]
    assert "--" in cmd
    sep_idx = cmd.index("--")
    assert cmd[sep_idx + 1] == valid_image_tag


def test_security_audit_endpoint_allows_omitted_image_tag(monkeypatch, tmp_path: Path):
    """GET /api/security/audit handles omitted image_tag cleanly without validation errors."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1")

    resp = client.get(
        "/api/security/audit",
        params={
            "skip_deps": "true",
            "no_taint": "true",
            "skip_semgrep": "true",
            "skip_trivy": "true",
        },
        headers=_auth_headers("inert-test-token-value"),
    )
    assert resp.status_code == 200
