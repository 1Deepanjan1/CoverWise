from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import router

app = create_service_app(
    "payment",
    "CoverWise Payment Service",
    database,
    [router],
    description="Simulated premium payments (test cards only) and transaction history.",
)
