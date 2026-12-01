from coverwise_common.http import call_service


def get_plan(plan_id: int, request_id: str | None = None) -> dict:
    return call_service("GET", "catalog", f"/catalog/plans/{plan_id}", request_id=request_id)
