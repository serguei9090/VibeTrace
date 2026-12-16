from typing import Any

from fastapi.testclient import TestClient

from vibetrace.server_api import get_api_token


class AuthenticatedTestClient(TestClient):
    """Loopback-addressed, Bearer-authenticated TestClient for existing API tests."""

    def __init__(self, app: Any, **kwargs: Any) -> None:
        kwargs.setdefault("base_url", "http://127.0.0.1")
        super().__init__(app, **kwargs)

    def request(self, *args: Any, **kwargs: Any) -> Any:
        headers = dict(kwargs.get("headers") or {})
        if not any(k.lower() == "authorization" for k in headers):
            headers["Authorization"] = f"Bearer {get_api_token()}"
        kwargs["headers"] = headers
        return super().request(*args, **kwargs)
