import logging

from coverwise_common.errors import ApiError
from coverwise_common.http import call_service
from coverwise_common.http import notify as _notify

logger = logging.getLogger("policy.clients")


def get_quote(quote_id: int, request_id: str | None = None) -> dict:
    return call_service("GET", "quote", f"/internal/quotes/{quote_id}", request_id=request_id)


def mark_quote_used(quote_id: int, request_id: str | None = None) -> None:
    # The UNIQUE quote_id constraint is the real duplicate guard, so this is best-effort.
    try:
        call_service("POST", "quote", f"/internal/quotes/{quote_id}/mark-used", request_id=request_id)
    except ApiError:
        logger.warning("mark_quote_used_failed", extra={"quote_id": quote_id})


def notify(*args, **kwargs) -> None:
    _notify(*args, **kwargs)
