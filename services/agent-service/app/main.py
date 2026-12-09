from coverwise_common.app_factory import create_service_app

from . import models  # noqa: F401 - register tables
from .database import database
from .routes import router

app = create_service_app(
    "agent",
    "CoverWise Agent Service",
    database,
    [router],
    description=(
        "LangGraph multi-agent orchestration (KYC, fraud, claim assessment, customer support). Advisory only: agents "
        "use read-only tools and every critical decision stays with a person."
    ),
)
