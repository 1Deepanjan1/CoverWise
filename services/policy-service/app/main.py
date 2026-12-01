from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import internal, router

app = create_service_app(
    "policy",
    "CoverWise Policy Service",
    database,
    [router, internal],
    description="Policy purchase, activation, renewal and management.",
)
