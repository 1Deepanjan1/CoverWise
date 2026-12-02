from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import router

app = create_service_app(
    "document",
    "CoverWise Document Service",
    database,
    [router],
    description="Insurance document upload, PDF extraction, chunking, metadata tagging and ingestion status.",
)
