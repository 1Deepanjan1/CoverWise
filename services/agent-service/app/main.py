from coverwise_common.app_factory import create_service_app
from coverwise_common.db import Database

from . import (
    memory,
    models,  # noqa: F401 - register tables
)
from .database import database
from .graph import get_graph
from .routes import router


def prepare(_db: Database) -> None:
    """Build the checkpointer and graph at startup, before any request is served.

    The PostgreSQL checkpointer's setup() runs CREATE INDEX CONCURRENTLY, which waits for every older open transaction
    in the database. Done lazily inside a request it deadlocked: a status request held a transaction while waiting for
    the graph lock that setup() held (CI run 5). At startup no request transaction exists, and later requests never
    run setup() again.
    """
    memory.migrate(_db)  # P7 columns on an existing support_conversations table (idempotent, keeps rows)
    get_graph()
    memory.cleanup_if_due(force=True)  # retention: memory older than SUPPORT_MEMORY_DAYS


app = create_service_app(
    "agent",
    "CoverWise Agent Service",
    database,
    [router],
    seed=prepare,
    description=(
        "LangGraph multi-agent orchestration (KYC, fraud, claim assessment, customer support). Advisory only: agents "
        "use read-only tools and every critical decision stays with a person."
    ),
)
