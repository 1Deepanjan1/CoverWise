"""Live test suites: run against the running stack through the API gateway (scripts/e2e.ps1)."""

import os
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
}


@pytest.fixture(scope="session")
def http():
    with httpx.Client(timeout=15.0) as client:
        try:
            client.get(f"{GATEWAY}/health").raise_for_status()
        except httpx.HTTPError as exc:  # fail loudly, never skip silently
            pytest.fail(f"Gateway not reachable at {GATEWAY}: start the stack with scripts\\start.ps1 ({exc})")
        yield client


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
