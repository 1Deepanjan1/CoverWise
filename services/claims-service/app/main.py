from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import router

app = create_service_app(
    "claims",
    "CoverWise Claims Service",
    database,
    [router],
    description="Claim submission, tracking, approval and rejection.",
)
