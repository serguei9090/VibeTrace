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


def test_root_html_accessible_without_auth_and_does_not_leak_token(monkeypatch):
    """GET / serves static HTML without disclosing VIBETRACE_API_TOKEN in HTML or headers."""
    secret_token = "canary-token-marker-12345"
    monkeypatch.setenv("VIBETRACE_API_TOKEN", secret_token)
    client = TestClient(app, base_url="http://127.0.0.1")

    resp = client.get("/")
    assert resp.status_code == 200
    assert "vibetrace-api-token" not in resp.text
    assert secret_token not in resp.text
    for header_val in resp.headers.values():
        assert secret_token not in header_val
    assert resp.headers.get("cache-control") == "no-store"

    # Unauthenticated client cannot access /api/* after loading GET /
    assert client.get("/api/hooks").status_code == 401


def test_session_exchange_endpoint_and_cookie_auth(monkeypatch, tmp_path: Path):
    """POST /api/auth/session issues a signed HttpOnly SameSite=Strict session cookie."""
    secret_token = "inert-test-token-value"
    monkeypatch.setenv("VIBETRACE_API_TOKEN", secret_token)
    monkeypatch.setattr(server_api, "project_root", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1")

    # Wrong token rejected with 401 and Cache-Control: no-store
    bad = client.post("/api/auth/session", json={"token": "wrong-token"})
    assert bad.status_code == 401
    assert bad.headers.get("cache-control") == "no-store"
    assert "vibetrace_session" not in bad.cookies

    # Untrusted Origin rejected with 403 even with valid token
    cross_origin = client.post(
        "/api/auth/session",
        headers={"Origin": "http://untrusted.example"},
        json={"token": secret_token},
    )
    assert cross_origin.status_code == 403

    # Valid token issues signed HttpOnly SameSite=Strict cookie without exposing raw token
    ok = client.post("/api/auth/session", json={"token": secret_token})
    assert ok.status_code == 200
    assert ok.json() == {"authenticated": True}
    assert ok.headers.get("cache-control") == "no-store"
    set_cookie = ok.headers.get("set-cookie", "")
    assert "vibetrace_session=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=strict" in set_cookie.lower()
    assert secret_token not in set_cookie

    # Session cookie authorizes GET /api/*, POST /api/*, and WebSocket /ws
    session_cookie = client.cookies.get("vibetrace_session")
    assert session_cookie
    assert client.get("/api/hooks").status_code == 200
    assert client.get("/api/auth/session").status_code == 200
    post_resp = client.post("/api/hooks", json={"action": "uninstall"})
    assert post_resp.status_code == 200
    with client.websocket_connect(
        "/ws",
        headers={"Host": "127.0.0.1", "Cookie": f"vibetrace_session={session_cookie}"},
    ):
        pass

    # CSRF protection: untrusted Origin on cookie-authenticated POST or /ws is rejected
    csrf_post = client.post(
        "/api/hooks",
        headers={"Origin": "http://untrusted.example"},
        json={"action": "uninstall"},
    )
    assert csrf_post.status_code == 403
    with pytest.raises(WebSocketDisconnect) as exc_ws_csrf:
        with client.websocket_connect(
            "/ws",
            headers={
                "Host": "127.0.0.1",
                "Origin": "http://untrusted.example",
                "Cookie": f"vibetrace_session={session_cookie}",
            },
        ):
            pass
    assert exc_ws_csrf.value.code == 1008

    # DELETE /api/auth/session clears the session cookie
    logout = client.delete("/api/auth/session")
    assert logout.status_code == 200
    assert logout.headers.get("cache-control") == "no-store"
    assert client.get("/api/hooks").status_code == 401


def test_session_cookie_sets_secure_flag_over_https(monkeypatch):
    """Session cookie includes Secure attribute over HTTPS or X-Forwarded-Proto: https."""
    secret_token = "inert-test-token-value"
    monkeypatch.setenv("VIBETRACE_API_TOKEN", secret_token)
    client = TestClient(app, base_url="http://127.0.0.1")

    resp = client.post(
        "/api/auth/session",
        headers={"X-Forwarded-Proto": "https"},
        json={"token": secret_token},
    )
    assert resp.status_code == 200
    assert "secure" in resp.headers.get("set-cookie", "").lower()


def test_tampered_session_cookie_rejected(monkeypatch):
    """Tampered or invalid session cookies are rejected on /api/* and /ws."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    client = TestClient(app, base_url="http://127.0.0.1")
    tampered = "9999999999.nonce.deadbeef"
    client.cookies.set("vibetrace_session", tampered)

    assert client.get("/api/hooks").status_code == 401
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            "/ws",
            headers={"Host": "127.0.0.1", "Cookie": f"vibetrace_session={tampered}"},
        ):
            pass
    assert exc_info.value.code == 1008


def test_one_time_bootstrap_url_sets_cookie_redirects_and_prevents_replay(monkeypatch):
    """GET /?token=<bootstrap> exchanges a one-time token for a session cookie and redirects."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "inert-test-token-value")
    monkeypatch.setenv("VIBETRACE_BOOTSTRAP_TOKEN", "one-time-bootstrap-secret-xyz")
    client = TestClient(app, base_url="http://127.0.0.1")

    # First use succeeds, redirects to / without token in URL, and sets HttpOnly cookie
    first = client.get("/?token=one-time-bootstrap-secret-xyz", follow_redirects=False)
    assert first.status_code == 303
    assert first.headers.get("location") == "/"
    assert first.headers.get("cache-control") == "no-store"
    set_cookie = first.headers.get("set-cookie", "")
    assert "vibetrace_session=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=strict" in set_cookie.lower()
    assert "inert-test-token-value" not in set_cookie

    # The received cookie authorizes /api/hooks
    assert client.get("/api/hooks").status_code == 200

    # Replaying the same one-time bootstrap token fails with 401
    replay_client = TestClient(app, base_url="http://127.0.0.1")
    replay = replay_client.get("/?token=one-time-bootstrap-secret-xyz", follow_redirects=False)
    assert replay.status_code == 401
    assert replay.headers.get("cache-control") == "no-store"
    assert replay_client.get("/api/hooks").status_code == 401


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
    monkeypatch, tmp_path: Path, capsys
):
    """cmd_serve generates default token, tracks non-loopback host, and prints bootstrap URL."""
    monkeypatch.setenv("VIBETRACE_API_TOKEN", "")
    monkeypatch.setenv("VIBETRACE_BIND_HOST", "")
    monkeypatch.delenv("VIBETRACE_API_TOKEN", raising=False)
    monkeypatch.delenv("VIBETRACE_BIND_HOST", raising=False)
    monkeypatch.delenv("VIBETRACE_BOOTSTRAP_TOKEN", raising=False)

    captured_env: dict[str, str | None] = {}

    def _fake_uvicorn_run(app_str: str, host: str, port: int) -> None:
        import os

        captured_env["token"] = os.environ.get("VIBETRACE_API_TOKEN")
        captured_env["bind_host"] = os.environ.get("VIBETRACE_BIND_HOST")
        captured_env["bootstrap"] = os.environ.get("VIBETRACE_BOOTSTRAP_TOKEN")

    args = argparse.Namespace(host="192.168.1.50", port=8765, path=str(tmp_path), root=None)
    with patch("uvicorn.run", side_effect=_fake_uvicorn_run):
        rc = cli_commands.cmd_serve(args)

    out = capsys.readouterr().out
    assert rc == 0
    assert captured_env["token"] is not None
    assert len(captured_env["token"]) >= 32
    assert captured_env["bind_host"] == "192.168.1.50"
    assert captured_env["bootstrap"] is not None
    assert len(captured_env["bootstrap"]) >= 32
    assert captured_env["bootstrap"] != captured_env["token"]
    assert f"http://192.168.1.50:8765/?token={captured_env['bootstrap']}" in out
    assert captured_env["token"] not in out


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
