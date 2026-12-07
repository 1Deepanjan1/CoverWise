"""Database helpers: one engine per service, session dependency."""

import logging
import time
from collections.abc import Callable, Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

_log = logging.getLogger("coverwise.db")


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str):
        is_sqlite = url.startswith("sqlite")
        connect_args = {"check_same_thread": False} if is_sqlite else {}
        self.engine: Engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
        if is_sqlite:
            event.listen(self.engine, "connect", _sqlite_pragmas)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)

    def wait_until_ready(
        self,
        timeout: float = 90.0,
        interval: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Block until the database accepts a query, so a service that starts while PostgreSQL is still initialising
        (or restarting) waits instead of crashing on its first CREATE TABLE. SQLite is always ready. Raises
        RuntimeError after `timeout` seconds; the error names the driver error class only, never the URL."""
        if self.engine.dialect.name == "sqlite":
            return
        deadline = clock() + timeout
        attempt = 0
        while True:
            attempt += 1
            try:
                with self.engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                if attempt > 1:
                    _log.info("database ready", extra={"attempts": attempt})
                return
            except Exception as exc:  # noqa: BLE001 - any driver error means "not ready yet"
                if clock() >= deadline:
                    detail = f"{attempt} attempts, last error: {type(exc).__name__}"
                    raise RuntimeError(f"database not ready after {timeout:.0f}s ({detail})") from None
                _log.warning("database not ready, retrying", extra={"attempt": attempt, "error": type(exc).__name__})
                sleep(interval)

    def create_all(self, base: type[DeclarativeBase]) -> None:
        base.metadata.create_all(self.engine)

    def session(self) -> Iterator[Session]:
        db = self.SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def ping(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:  # noqa: BLE001 - health check must never raise
            return False


def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.close()
