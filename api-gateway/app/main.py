"""CoverWise API Gateway: single entry point for the frontend.

Responsibilities: CORS, JWT pre-validation, routing /api/<prefix>/... to services,
blocking /internal routes, request-id propagation, aggregated health.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from coverwise_common import config
from coverwise_common.errors import ApiError, error_response, register_error_handlers
from coverwise_common.logging_setup import add_request_middleware, setup_logging
from coverwise_common.security import decode_token

setup_logging("api-gateway")
logger = logging.getLogger("gateway")

# public path prefix -> service name (see ARCHITECTURE.md §7)
ROUTES = {
    "auth": "auth",
    "customers": "customer",
    "catalog": "catalog",
    "quotes": "quote",
    "policies": "policy",
    "payments": "payment",
    "claims": "claims",
    "notifications": "notification",
}

# (method, path prefix) pairs reachable without a token
PUBLIC = [
    ("POST", "auth/register"),
    ("POST", "auth/login"),
    ("GET", "catalog/"),
    ("GET", "quotes/compare"),
]

FORWARD_HEADERS = ("authorization", "content-type", "idempotency-key", "accept")
MAX_BODY_BYTES = 1_000_000


def is_public(method: str, path: str) -> bool:
    return any(method == m and (path == p.rstrip("/") or path.startswith(p)) for m, p in PUBLIC)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
    yield
    await app.state.http.aclose()


app = FastAPI(
    title="CoverWise API Gateway",
    version="1.0.0",
    description="Routes /api/<resource>/... to the owning microservice. See each service's /docs for schemas.",
    lifespan=lifespan,
)
add_request_middleware(app)
register_error_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
    max_age=600,
)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok", "service": "api-gateway"}


@app.get("/health/services", tags=["health"])
async def services_health(request: Request):
    async def check(name: str):
        try:
            r = await request.app.state.http.get(f"{config.service_url(name)}/health", timeout=3.0)
            body = r.json()
            return name, {"status": body.get("status", "unknown"), "database": body.get("database")}
        except Exception:  # noqa: BLE001 - report as down, never raise
            return name, {"status": "down", "database": None}

    results = dict(await asyncio.gather(*(check(s) for s in sorted(set(ROUTES.values())))))
    overall = "ok" if all(v["status"] == "ok" for v in results.values()) else "degraded"
    return {"status": overall, "gateway": "ok", "services": results}


@app.api_route("/api/{prefix}/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
@app.api_route("/api/{prefix}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
async def proxy(prefix: str, request: Request, path: str = ""):
    service = ROUTES.get(prefix)
    full_path = f"{prefix}/{path}".rstrip("/")
    if not service or "internal" in full_path.split("/"):
        raise ApiError(404, "Route not found")

    if not is_public(request.method, full_path):
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            raise ApiError(401, "Authentication required")
        decode_token(auth[7:])  # raises 401 on invalid/expired token; services re-verify

    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise ApiError(413, "Request body too large", "PAYLOAD_TOO_LARGE")

    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS}
    headers["X-Request-ID"] = request.state.request_id
    url = f"{config.service_url(service)}/{full_path}"
    try:
        upstream = await request.app.state.http.request(
            request.method, url, params=request.query_params, content=body, headers=headers
        )
    except httpx.HTTPError as exc:
        logger.warning("upstream_unreachable", extra={"target": service, "error": type(exc).__name__})
        return error_response(request, 503, "SERVICE_UNAVAILABLE", f"The {service} service is unavailable")

    passthrough = {"content-type": upstream.headers.get("content-type", "application/json")}
    return Response(content=upstream.content, status_code=upstream.status_code, headers=passthrough)
