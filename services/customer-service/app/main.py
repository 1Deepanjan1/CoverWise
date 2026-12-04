from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .kyc_routes import internal as kyc_internal
from .kyc_routes import purge_on_startup
from .kyc_routes import router as kyc_router
from .routes import internal, router

app = create_service_app(
    "customer",
    "CoverWise Customer Service",
    database,
    [router, internal, kyc_router, kyc_internal],
    seed=purge_on_startup,  # KYC retention: delete expired documents at every start
    description="Customer profiles, personal information and digital KYC.",
)
