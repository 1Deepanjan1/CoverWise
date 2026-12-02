"""Outbound service-to-service HTTP helpers."""

import logging

import httpx

from . import config
from .errors import ApiError

logger = logging.getLogger("coverwise.http")
TIMEOUT = httpx.Timeout(5.0)

# One pooled client per process: creating a client per call rebuilds the TLS context (~300 ms).
# httpx.Client is thread-safe, so it can be shared by FastAPI's threadpool workers.
_client = httpx.Client(timeout=TIMEOUT)


def internal_headers(request_id: str | None = None) -> dict[str, str]:
    headers = {"X-Internal-Token": config.internal_token()}
    if request_id:
        headers["X-Request-ID"] = request_id
    return headers


def call_service(method: str, service: str, path: str, *, json=None, params=None, request_id=None, timeout=None):
    """Call another service; map network/5xx failures to 503/502 and pass 4xx through.

    `timeout` (seconds) overrides the default 5 s, e.g. for document ingestion.
    """
    url = f"{config.service_url(service)}{path}"
    extra = {"timeout": timeout} if timeout else {}
    try:
        resp = _client.request(method, url, json=json, params=params, headers=internal_headers(request_id), **extra)
    except httpx.HTTPError as exc:
        logger.warning("upstream_unreachable", extra={"target": service, "path": path, "error": type(exc).__name__})
        raise ApiError(503, f"The {service} service is unavailable") from exc
    if resp.status_code >= 500:
        logger.warning("upstream_error", extra={"target": service, "path": path, "status": resp.status_code})
        raise ApiError(502, f"The {service} service returned an error")
    if resp.status_code >= 400:
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        raise ApiError(resp.status_code, err.get("message", "Upstream request failed"), err.get("code"))
    return resp.json() if resp.content else None


def notify(user_id: int, type_: str, title: str, message: str, reference: str | None = None, request_id=None) -> None:
    """Best-effort notification; never breaks the calling business operation."""
    try:
        call_service(
            "POST",
            "notification",
            "/internal/notifications",
            json={"user_id": user_id, "type": type_, "title": title, "message": message, "reference": reference},
            request_id=request_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("notification_failed", extra={"type": type_, "error": type(exc).__name__})
