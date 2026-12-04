"""JSON structured logging + request-id/access-log middleware."""

import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime

from fastapi import FastAPI, Request

from .pii import mask_pii

_RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime", "color_message"}


# Last line of defence: log calls should never pass personal data, but if one does it is masked here.
_SECRET_KEYS = {"password", "token", "access_token", "authorization", "secret", "api_key", "cookie"}
_SAFE_KEYS = {"request_id", "method", "status", "duration_ms", "user_id"}  # ids, not personal data


def _clean(key: str, value):
    if key.lower() in _SECRET_KEYS:
        return "[REDACTED]"
    if isinstance(value, str) and key not in _SAFE_KEYS:
        return mask_pii(value)[0]
    return value


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": mask_pii(record.getMessage())[0],
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = _clean(key, value)
        return json.dumps(payload, default=str)


def setup_logging(service: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def add_request_middleware(app: FastAPI) -> None:
    access = logging.getLogger("coverwise.access")

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = rid[:64]
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        # Method, path, status, timing only: no bodies, headers or query values (may hold PII/tokens).
        access.info(
            "request",
            extra={
                "request_id": request.state.request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            },
        )
        return response
