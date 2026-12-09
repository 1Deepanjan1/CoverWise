"""LangGraph checkpointer: PostgreSQL in containers (the service's own database), SQLite natively and in tests.

Checkpoints make runs durable: a run waiting for human review survives a restart and resumes from the saved state.
"""

import logging
import sqlite3
import threading

from langgraph.checkpoint.base import BaseCheckpointSaver

from . import settings

logger = logging.getLogger("agent.checkpoint")
_lock = threading.Lock()
_saver: BaseCheckpointSaver | None = None


def _postgres(url: str) -> BaseCheckpointSaver:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        url,
        min_size=1,
        max_size=5,
        open=True,
        check=ConnectionPool.check_connection,  # drop connections broken by a database restart before use
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    saver = PostgresSaver(pool)
    saver.setup()  # creates/migrates the checkpoint tables (idempotent)
    return saver


def _sqlite(path: str) -> BaseCheckpointSaver:
    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = sqlite3.connect(path, check_same_thread=False)  # SqliteSaver serialises access with its own lock
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


def get_checkpointer() -> BaseCheckpointSaver:
    global _saver
    with _lock:
        if _saver is None:
            target = settings.checkpoint_target()
            backend = "postgres" if target.startswith("postgresql") else "sqlite"
            _saver = _postgres(target) if backend == "postgres" else _sqlite(target)
            logger.info("checkpointer_ready", extra={"backend": backend})
        return _saver


def reset_for_tests() -> None:
    global _saver
    with _lock:
        _saver = None
