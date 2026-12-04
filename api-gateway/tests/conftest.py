import sys
from pathlib import Path

GATEWAY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY_DIR.parent / "services" / "common"))
sys.path.insert(0, str(GATEWAY_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("gateway")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app, limiter  # noqa: E402


class Upstream:
    """Records proxied requests and returns a canned JSON response."""

    def __init__(self):
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.port == 8008 and request.url.path == "/health":
            raise httpx.ConnectError("down")
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "database": "up"})
        if request.url.path == "/assistant/chat":
            sse = b'event: meta\ndata: {"conversation_id": "c1"}\n\nevent: done\ndata: {"answer": "ok"}\n\n'
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        if request.url.path.endswith("/file"):
            return httpx.Response(
                200,
                content=b"%PDF-1.4",
                headers={
                    "content-type": "application/pdf",
                    "content-disposition": 'inline; filename="a.pdf"',
                    "x-content-type-options": "nosniff",
                    "set-cookie": "should-not-pass=1",
                },
            )
        return httpx.Response(200, json={"ok": True, "path": request.url.path})


@pytest.fixture()
def upstream():
    return Upstream()


@pytest.fixture()
def client(upstream):
    limiter.reset()
    with TestClient(app) as c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(upstream.handler))
        yield c
