from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import internal, router
from .setup_db import after_create, before_create

app = create_service_app(
    "rag",
    "CoverWise RAG Service",
    database,
    [router, internal],
    seed=after_create,
    before_create=before_create,
    description="Knowledge index (pgvector / SQLite), hybrid retrieval and the AI Policy Assistant with citations.",
)
