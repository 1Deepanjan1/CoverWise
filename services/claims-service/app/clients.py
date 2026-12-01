from coverwise_common.http import call_service
from coverwise_common.http import notify as _notify


def get_policy(policy_id: int, request_id: str | None = None) -> dict:
    return call_service("GET", "policy", f"/internal/policies/{policy_id}", request_id=request_id)


def notify(*args, **kwargs) -> None:
    _notify(*args, **kwargs)
