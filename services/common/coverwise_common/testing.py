"""Helpers for service unit tests (isolated temp SQLite DB, test secrets, auth headers)."""

import os
import tempfile
from pathlib import Path


def setup_test_env(service: str) -> Path:
    """Must run before importing the service's app package."""
    tmp = Path(tempfile.mkdtemp(prefix=f"cw-{service}-"))
    os.environ[f"{service.upper()}_DATABASE_URL"] = "sqlite:///" + (tmp / "test.db").as_posix()
    # Test-only values generated for unit tests; real values come from .env.
    os.environ["JWT_SECRET"] = "unit-test-jwt-secret-not-for-production-0123456789"
    os.environ["INTERNAL_SERVICE_TOKEN"] = "unit-test-internal-token"
    os.environ["JWT_EXPIRE_MINUTES"] = "60"
    return tmp


def auth_header(user_id: int = 1, role: str = "customer", email: str | None = None) -> dict[str, str]:
    from .security import create_access_token

    token, _ = create_access_token(user_id, email or f"user{user_id}@example.test", role)
    return {"Authorization": f"Bearer {token}"}


def internal_header() -> dict[str, str]:
    return {"X-Internal-Token": os.environ["INTERNAL_SERVICE_TOKEN"]}


class CallRecorder:
    """Stand-in for call_service/notify: records calls, returns canned responses by (method, path)."""

    def __init__(self, responses: dict | None = None):
        self.calls: list[tuple] = []
        self.responses = responses or {}

    def __call__(self, method, service=None, path=None, **kwargs):
        self.calls.append((method, service, path, kwargs))
        handler = self.responses.get((method, path))
        if callable(handler):
            return handler(kwargs)
        if isinstance(handler, Exception):
            raise handler
        return handler
