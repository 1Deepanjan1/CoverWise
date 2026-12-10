from coverwise_common.http import call_service
from coverwise_common.http import notify as _notify


def get_policy(policy_id: int, request_id: str | None = None) -> dict:
    return call_service("GET", "policy", f"/internal/policies/{policy_id}", request_id=request_id)


def get_plan(plan_id: int, request_id: str | None = None) -> dict:
    """Published plan terms (catalog): exclusions and features such as co-payment. Public catalog data."""
    return call_service("GET", "catalog", f"/plans/{plan_id}", request_id=request_id)


def get_kyc_signals(user_id: int, request_id: str | None = None) -> dict:
    """Identity counts for the fraud scorer (customer-service; status and counts only, no document data)."""
    return call_service("GET", "customer", f"/internal/customers/{user_id}/kyc-signals", request_id=request_id)


def notify(*args, **kwargs) -> None:
    _notify(*args, **kwargs)
