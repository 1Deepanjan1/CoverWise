from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import internal, router

app = create_service_app(
    "notification",
    "CoverWise Notification Service",
    database,
    [router, internal],
    description="In-app notifications for purchases, payments and claim updates.",
)
