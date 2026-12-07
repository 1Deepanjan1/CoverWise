"""Database.wait_until_ready: services wait for PostgreSQL instead of crashing while it initialises or restarts."""

import pytest
from sqlalchemy.exc import OperationalError

from coverwise_common.db import Database


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FlakyEngine:
    """Stands in for a PostgreSQL engine that refuses connections `failures` times."""

    def __init__(self, failures: int):
        self.failures = failures
        self.attempts = 0
        self.dialect = type("Dialect", (), {"name": "postgresql"})()

    def connect(self):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise OperationalError("SELECT 1", {}, Exception("the database system is starting up"))
        engine = self

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, _stmt):
                return engine

        return Conn()


def make_db(engine) -> Database:
    db = Database("sqlite://")
    db.engine = engine
    return db


def test_returns_once_the_database_answers():
    clock, engine = FakeClock(), FlakyEngine(failures=3)
    make_db(engine).wait_until_ready(timeout=30, interval=2, sleep=clock.sleep, clock=clock)
    assert engine.attempts == 4
    assert clock.sleeps == [2, 2, 2]


def test_gives_up_after_the_timeout_without_leaking_the_url():
    clock, engine = FakeClock(), FlakyEngine(failures=10_000)
    with pytest.raises(RuntimeError) as exc:
        make_db(engine).wait_until_ready(timeout=10, interval=2, sleep=clock.sleep, clock=clock)
    message = str(exc.value)
    assert "not ready after 10s" in message and "OperationalError" in message
    assert "postgresql" not in message and "@" not in message  # never the connection URL or password
    assert clock.now >= 10


def test_sqlite_is_always_ready():
    db = Database("sqlite://")

    def no_sleep(_s):
        raise AssertionError("must not wait for SQLite")

    db.wait_until_ready(timeout=1, sleep=no_sleep)
