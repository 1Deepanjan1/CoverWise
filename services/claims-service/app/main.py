from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .document_routes import router as document_router
from .internal_routes import internal
from .routes import router

app = create_service_app(
    "claims",
    "CoverWise Claims Service",
    database,
    [router, document_router, internal],
    description="Claim submission, tracking, supporting documents with automatic checks, approval and rejection.",
)
