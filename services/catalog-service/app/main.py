from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import router
from .seed import seed

app = create_service_app(
    "catalog",
    "CoverWise Insurance Catalog Service",
    database,
    [router],
    seed=seed,
    description="Insurance providers, categories, plans, coverage and benefits.",
)
