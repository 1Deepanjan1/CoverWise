"""Live test suites: run against the running stack through the API gateway (scripts/e2e.ps1)."""

import os
import random
import uuid
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

GATEWAY = os.getenv("GATEWAY_URL", "http://127.0.0.1:8000")
API = f"{GATEWAY}/api"
SERVICE_PORTS = {
    "auth": 8001,
    "customer": 8002,
    "catalog": 8003,
    "quote": 8004,
    "policy": 8005,
    "payment": 8006,
    "claims": 8007,
    "notification": 8008,
    "document": 8009,
    "rag": 8010,
    "agent": 8011,
}


def make_pdf(lines: list[str]) -> bytes:
    """Build a tiny valid one-page PDF with the given text lines (Helvetica), for upload tests."""
    text_ops = ["BT", "/F1 12 Tf", "14 TL", "72 760 Td"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        text_ops.append(f"({safe}) Tj T*")
    text_ops.append("ET")
    stream = "\n".join(text_ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


@pytest.fixture(scope="session")
def http():
    # Each request looks like a different client (benchmark range 198.18.0.0/15) so the gateway's per-IP rate limits,
    # which see every local request as 127.0.0.1, don't throttle the suite. test_security.py tests the limits.
    def spread(request: httpx.Request) -> None:
        ip = f"198.{random.randint(18, 19)}.{random.randint(0, 255)}.{random.randint(1, 254)}"
        request.headers.setdefault("X-Forwarded-For", ip)

    with httpx.Client(timeout=15.0, event_hooks={"request": [spread]}) as client:
        try:
            client.get(f"{GATEWAY}/health").raise_for_status()
        except httpx.HTTPError as exc:  # fail loudly, never skip silently
            pytest.fail(f"Gateway not reachable at {GATEWAY}: start the stack with scripts\\start.ps1 ({exc})")
        yield client


def describe(r: httpx.Response) -> str:
    """One sanitized line for an assertion message: method, path, status and the error envelope's code, message and
    request id. Never the request, headers, query values or a success body, which can hold tokens or personal data."""
    try:
        body = r.json()
    except ValueError:
        body = None
    err = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), dict) else {}
    parts = [f"{r.request.method} {r.request.url.path} -> HTTP {r.status_code}"]
    for key in ("code", "message", "request_id"):
        if err.get(key):
            parts.append(f"{key}={str(err[key])[:160]}")
    if not err and r.status_code >= 400:
        parts.append("(no error envelope)")
    return " ".join(parts)


def expect(r: httpx.Response, *statuses: int) -> dict:
    """Assert the status (default 200/201) and return the JSON body; on failure the message says what came back."""
    assert r.status_code in (statuses or (200, 201)), describe(r)
    return r.json()


def login(http, email, password) -> dict:
    r = http.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin_headers(http):
    return login(http, os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"])


def register_customer(http, name="Test Customer") -> tuple[dict, dict]:
    email = f"e2e-{uuid.uuid4().hex[:10]}@coverwise.test"
    password = f"E2e-{uuid.uuid4().hex[:8]}1"  # generated per run
    r = http.post(f"{API}/auth/register", json={"email": email, "password": password, "full_name": name})
    assert r.status_code == 201, r.text
    return r.json(), login(http, email, password)


@pytest.fixture()
def customer(http):
    return register_customer(http)
