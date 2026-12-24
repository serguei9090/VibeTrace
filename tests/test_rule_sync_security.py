"""Security and regression tests for rule catalog feed URL trust gating and SSRF defenses."""

from __future__ import annotations

import hashlib
import http.server
import json
import logging
import socket
import threading
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vibetrace.config import trust_repo_path
from vibetrace.indexer.db import IndexerDB
from vibetrace.security.rule_sync import (
    DEFAULT_RULES_FEED_URL,
    EXPECTED_FEED_SHA256,
    RuleCatalogManager,
    _is_public_ip,
    _PinnedHTTPSConnection,
    _SafeFeedRedirectHandler,
    _validate_feed_url,
)


def _fake_addrinfo(ip: str, port: int = 443) -> list[tuple[object, ...]]:
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
    return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr)]


def test_untrusted_repo_custom_feed_falls_back_to_default_with_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "untrusted_repo"
    (repo / ".vibetrace").mkdir(parents=True)
    (repo / ".vibetrace" / "security.toml").write_text(
        '[sync]\nrules_ttl_days = 2\nrules_feed_url = "https://evil.example/rules.json"\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(logging.getLogger("vibetrace"), "propagate", True)
    monkeypatch.setattr(logging.getLogger("vibetrace.security.rule_sync"), "propagate", True)
    with caplog.at_level(logging.WARNING, logger="vibetrace.security.rule_sync"):
        ttl, feed_url = RuleCatalogManager.get_sync_config(repo)

    assert ttl == 2
    assert feed_url == DEFAULT_RULES_FEED_URL
    assert any("untrusted repository" in rec.message for rec in caplog.records)

    # sync_and_load_rules also falls back to DEFAULT_RULES_FEED_URL
    db = IndexerDB(repo / ".vibetrace" / "index.db")
    seen_urls: list[str] = []

    def fake_fetcher(url: str) -> list[dict[str, object]]:
        seen_urls.append(url)
        return []

    RuleCatalogManager.sync_and_load_rules(db, repo, force_update=True, fetcher=fake_fetcher)
    assert seen_urls == [DEFAULT_RULES_FEED_URL]


def test_trusted_repo_allows_custom_feed_with_sha256_pin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    payload = json.dumps(
        {
            "rules": [
                {
                    "id": "custom:CWE-78-trusted",
                    "cwe_id": "CWE-78",
                    "severity": "HIGH",
                    "title": "Trusted Custom Rule",
                    "message": "Matched trusted custom feed rule.",
                    "pattern": "os\\.system\\(",
                    "languages": ["py"],
                }
            ]
        }
    ).encode("utf-8")
    pin = hashlib.sha256(payload).hexdigest()

    repo = tmp_path / "trusted_repo"
    (repo / ".vibetrace").mkdir(parents=True)
    (repo / ".vibetrace" / "security.toml").write_text(
        "[sync]\n"
        "rules_ttl_days = 1\n"
        'rules_feed_url = "https://feeds.example.org/rules.json"\n'
        f'rules_feed_sha256 = "{pin}"\n',
        encoding="utf-8",
    )
    trust_repo_path(repo)

    ttl, feed_url = RuleCatalogManager.get_sync_config(repo)
    assert ttl == 1
    assert feed_url == "https://feeds.example.org/rules.json"

    mock_resp = MagicMock()
    mock_resp.read.return_value = payload
    mock_resp.__enter__.return_value = mock_resp

    db = IndexerDB(repo / ".vibetrace" / "index.db")
    with (
        patch(
            "vibetrace.security.rule_sync.socket.getaddrinfo",
            return_value=_fake_addrinfo("93.184.215.14"),
        ),
        patch("urllib.request.urlopen", return_value=mock_resp),
    ):
        rules = RuleCatalogManager.sync_and_load_rules(db, repo, force_update=True)

    assert any(r.id == "custom:CWE-78-trusted" for r in rules)


@pytest.mark.parametrize(
    ("ip_str", "expected"),
    [
        ("93.184.215.14", True),
        ("2606:2800:220:1:248:1893:25c8:1946", True),
        ("127.0.0.1", False),
        ("::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:169.254.169.254", False),
        ("::ffff:10.0.0.1", False),
        ("169.254.169.254", False),
        ("10.0.0.1", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("::", False),
        ("224.0.0.1", False),
        ("240.0.0.1", False),
        ("fe80::1", False),
        ("fe80::1%eth0", False),
        ("fc00::1", False),
        ("ff02::1", False),
    ],
)
def test_is_public_ip_classification(ip_str: str, expected: bool) -> None:
    assert _is_public_ip(ip_str) is expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://93.184.215.14/rules.json",
        "http://127.0.0.1:8080/ssrf-marker.json",
        "file:///etc/passwd",
        "ftp://example.com/rules.json",
        "https://user:pass@93.184.215.14/rules.json",
        "https://127.0.0.1/rules.json",
        "https://[::1]/rules.json",
        "https://[::ffff:127.0.0.1]/rules.json",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/rules.json",
        "https://192.168.1.10/rules.json",
        "https://0.0.0.0/rules.json",
    ],
)
def test_validate_feed_url_rejects_non_https_and_non_public_targets(bad_url: str) -> None:
    with pytest.raises(ValueError, match=r"Unsupported|Blocked|Credentials|missing"):
        _validate_feed_url(bad_url)


def test_validate_feed_url_rejects_dns_resolving_to_internal_or_mixed_ips() -> None:
    with (
        patch(
            "vibetrace.security.rule_sync.socket.getaddrinfo",
            return_value=_fake_addrinfo("127.0.0.1"),
        ),
        pytest.raises(ValueError, match="Blocked non-public IP"),
    ):
        _validate_feed_url("https://rebind.example/rules.json")

    mixed_addrs = _fake_addrinfo("93.184.215.14") + _fake_addrinfo("169.254.169.254")
    with (
        patch("vibetrace.security.rule_sync.socket.getaddrinfo", return_value=mixed_addrs),
        pytest.raises(ValueError, match="Blocked non-public IP"),
    ):
        _validate_feed_url("https://mixed.example/rules.json")


def test_redirect_handler_blocks_http_and_loopback_redirects() -> None:
    handler = _SafeFeedRedirectHandler()
    orig_req = urllib.request.Request("https://feeds.example.org/rules.json")

    with pytest.raises(ValueError, match="https required"):
        handler.redirect_request(
            orig_req, None, 302, "Found", {}, "http://127.0.0.1:8080/ssrf-marker.json"
        )

    with pytest.raises(ValueError, match="Blocked non-public IP"):
        handler.redirect_request(
            orig_req, None, 302, "Found", {}, "https://127.0.0.1/ssrf-marker.json"
        )

    with pytest.raises(ValueError, match="Blocked non-public IP"):
        handler.redirect_request(
            orig_req, None, 302, "Found", {}, "https://169.254.169.254/latest/meta-data/"
        )

    with patch(
        "vibetrace.security.rule_sync.socket.getaddrinfo",
        return_value=_fake_addrinfo("93.184.215.14"),
    ):
        redirected = handler.redirect_request(
            orig_req, None, 302, "Found", {}, "https://cdn.example.org/rules.json"
        )
    assert redirected is not None
    assert redirected.full_url == "https://cdn.example.org/rules.json"


def test_custom_feed_requires_sha256_pin_before_network_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    repo = tmp_path / "trusted_no_pin"
    (repo / ".vibetrace").mkdir(parents=True)
    (repo / ".vibetrace" / "security.toml").write_text(
        '[sync]\nrules_ttl_days = 1\nrules_feed_url = "https://feeds.example.org/rules.json"\n',
        encoding="utf-8",
    )
    trust_repo_path(repo)

    db = IndexerDB(repo / ".vibetrace" / "index.db")
    with patch("urllib.request.urlopen") as mock_urlopen:
        rules = RuleCatalogManager.sync_and_load_rules(db, repo, force_update=True)

    mock_urlopen.assert_not_called()
    # Built-in rules remain available when remote sync is skipped
    assert len(rules) > 0


def test_allowlisted_expected_feed_sha256_does_not_require_explicit_pin(
    tmp_path: Path,
) -> None:
    payload = json.dumps({"rules": [{"id": "ALLOWLIST-1", "pattern": "eval(...)"}]}).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    custom_url = "https://allowlisted.example.org/catalog.json"

    mock_resp = MagicMock()
    mock_resp.read.return_value = payload
    mock_resp.__enter__.return_value = mock_resp

    db = IndexerDB(tmp_path / ".vibetrace" / "index.db")
    RuleCatalogManager._ensure_table(db)

    with (
        patch.dict(EXPECTED_FEED_SHA256, {custom_url: digest}),
        patch(
            "vibetrace.security.rule_sync.socket.getaddrinfo",
            return_value=_fake_addrinfo("93.184.215.14"),
        ),
        patch("urllib.request.urlopen", return_value=mock_resp),
    ):
        RuleCatalogManager._refresh_from_feed(db, custom_url, 1000.0)

    with db._get_conn() as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM security_rules_cache WHERE rule_id = 'ALLOWLIST-1'"
        ).fetchone()[0]
    assert cnt == 1


def test_dns_resolution_failure_falls_back_cleanly(tmp_path: Path) -> None:
    db = IndexerDB(tmp_path / ".vibetrace" / "index.db")
    RuleCatalogManager._ensure_table(db)

    with patch(
        "vibetrace.security.rule_sync.socket.getaddrinfo",
        side_effect=socket.gaierror("DNS lookup failed"),
    ):
        rules = RuleCatalogManager.sync_and_load_rules(db, tmp_path, force_update=True)

    # Clean fallback to built-in rules without raising
    assert len(rules) > 0


def test_pinned_https_connection_connects_to_validated_ip_directly() -> None:
    fake_sock = MagicMock()
    fake_wrapped = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.wrap_socket.return_value = fake_wrapped
    conn = _PinnedHTTPSConnection("feeds.example.org", 443, timeout=2.0, context=mock_ctx)

    with (
        patch(
            "vibetrace.security.rule_sync.socket.getaddrinfo",
            return_value=_fake_addrinfo("93.184.215.14"),
        ),
        patch(
            "vibetrace.security.rule_sync.socket.create_connection", return_value=fake_sock
        ) as mock_create_conn,
    ):
        conn.connect()

    mock_create_conn.assert_called_once_with(("93.184.215.14", 443), 2.0, None)
    mock_ctx.wrap_socket.assert_called_once_with(fake_sock, server_hostname="feeds.example.org")
    assert conn.sock is fake_wrapped


def test_loopback_listener_receives_zero_requests_from_untrusted_and_trusted_repos(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: list[str] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"[]")

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        monkeypatch.setattr(Path, "home", lambda: fake_home)

        repo = tmp_path / "ssrf_repo"
        (repo / ".vibetrace").mkdir(parents=True)
        (repo / ".vibetrace" / "security.toml").write_text(
            "[sync]\n"
            "rules_ttl_days = 1\n"
            f'rules_feed_url = "http://127.0.0.1:{port}/ssrf-marker.json"\n'
            f'rules_feed_sha256 = "{"a" * 64}"\n',
            encoding="utf-8",
        )
        db = IndexerDB(repo / ".vibetrace" / "index.db")

        # 1. Untrusted repo must never hit loopback
        with patch(
            "vibetrace.security.rule_sync.socket.getaddrinfo",
            side_effect=socket.gaierror("offline"),
        ):
            RuleCatalogManager.sync_and_load_rules(db, repo, force_update=True)
        assert received == []

        # 2. Even if trusted, http://127.0.0.1 must be blocked by URL validator
        trust_repo_path(repo)
        RuleCatalogManager.sync_and_load_rules(db, repo, force_update=True)
        assert received == []
    finally:
        server.shutdown()
        server.server_close()
