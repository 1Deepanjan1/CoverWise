"""Environment-driven configuration. Secrets come only from env / .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(REPO_ROOT / ".env", override=False)

SERVICE_PORTS = {
    "gateway": 8000,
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


def env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def require_env(name: str) -> str:
    value = env(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def database_url(service: str) -> str:
    """<SERVICE>_DATABASE_URL, else a per-service SQLite file under data/."""
    url = env(f"{service.upper()}_DATABASE_URL")
    if url:
        return url
    data_dir = Path(env("DATA_DIR", str(REPO_ROOT / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + (data_dir / f"{service}.db").as_posix()


def service_url(service: str) -> str:
    # 127.0.0.1, not "localhost": on Windows "localhost" tries IPv6 (::1) first and waits ~2 s
    # before falling back, because Uvicorn binds to IPv4 only.
    return env(f"{service.upper()}_SERVICE_URL", f"http://127.0.0.1:{SERVICE_PORTS[service]}")


def jwt_secret() -> str:
    return require_env("JWT_SECRET")


def internal_token() -> str:
    return require_env("INTERNAL_SERVICE_TOKEN")


def jwt_expire_minutes() -> int:
    return int(env("JWT_EXPIRE_MINUTES", "60"))


def cors_origins() -> list[str]:
    raw = env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [o.strip() for o in raw.split(",") if o.strip()]
