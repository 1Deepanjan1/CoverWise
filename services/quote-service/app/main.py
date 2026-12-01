from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import internal, router

app = create_service_app(
    "quote",
    "CoverWise Quote & Comparison Service",
    database,
    [router, internal],
    description="Premium estimation, quote generation and plan comparison.",
)
