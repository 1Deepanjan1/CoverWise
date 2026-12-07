"""Builds a FastAPI app with logging, errors, health and DB wired in."""

from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from . import config
from .db import Base, Database
from .errors import register_error_handlers
from .logging_setup import add_request_middleware, setup_logging


def create_service_app(
    name: str,
    title: str,
    database: Database,
    routers: list[APIRouter],
    seed: Callable[[Database], None] | None = None,
    description: str = "",
    before_create: Callable[[Database], None] | None = None,
) -> FastAPI:
    setup_logging(f"{name}-service")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # PostgreSQL may still be initialising or restarting when the container starts: wait for it first
        database.wait_until_ready(timeout=float(config.env("DB_STARTUP_TIMEOUT", "90") or "90"))
        if before_create:  # e.g. CREATE EXTENSION vector, which must exist before tables are created
            before_create(database)
        database.create_all(Base)
        if seed:
            seed(database)
        yield

    app = FastAPI(title=title, description=description, version="1.0.0", lifespan=lifespan)
    add_request_middleware(app)
    register_error_handlers(app)

    @app.get("/health", tags=["health"])
    def health():
        db_ok = database.ping()
        return {
            "status": "ok" if db_ok else "degraded",
            "service": f"{name}-service",
            "database": "up" if db_ok else "down",
        }

    for router in routers:
        app.include_router(router)
    return app
