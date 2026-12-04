"""API contract validation: each live service exposes the endpoints documented in ARCHITECTURE.md §7."""

import pytest

from tests.conftest import SERVICE_PORTS

EXPECTED = {
    "auth": {("post", "/auth/register"), ("post", "/auth/login"), ("get", "/auth/me"), ("get", "/auth/users")},
    "customer": {
        ("get", "/customers/me"),
        ("put", "/customers/me"),
        ("get", "/customers"),
        ("post", "/internal/customers"),
        ("get", "/customers/me/kyc"),
        ("post", "/customers/me/kyc"),
        ("get", "/customers/kyc"),
        ("get", "/customers/kyc/{submission_id}"),
        ("get", "/customers/kyc/{submission_id}/file"),
        ("post", "/customers/kyc/{submission_id}/review"),
        ("post", "/customers/kyc/{submission_id}/recheck"),
        ("get", "/internal/customers/{user_id}/kyc"),
    },
    "catalog": {
        ("get", "/catalog/categories"),
        ("get", "/catalog/providers"),
        ("get", "/catalog/plans"),
        ("get", "/catalog/plans/{plan_id}"),
        ("post", "/catalog/plans"),
        ("put", "/catalog/plans/{plan_id}"),
        ("delete", "/catalog/plans/{plan_id}"),
        ("get", "/catalog/admin/plans"),
    },
    "quote": {
        ("get", "/quotes/compare"),
        ("post", "/quotes"),
        ("get", "/quotes"),
        ("get", "/quotes/{quote_id}"),
        ("get", "/internal/quotes/{quote_id}"),
        ("post", "/internal/quotes/{quote_id}/mark-used"),
    },
    "policy": {
        ("post", "/policies"),
        ("get", "/policies"),
        ("get", "/policies/{policy_id}"),
        ("post", "/policies/{policy_id}/cancel"),
        ("post", "/policies/{policy_id}/renew"),
        ("get", "/policies/admin/all"),
        ("get", "/internal/policies/{policy_id}"),
        ("post", "/internal/policies/{policy_id}/activate"),
    },
    "payment": {
        ("post", "/payments"),
        ("get", "/payments"),
        ("get", "/payments/{payment_id}"),
        ("post", "/payments/{payment_id}/retry-activation"),
        ("get", "/payments/admin/all"),
    },
    "claims": {
        ("post", "/claims"),
        ("get", "/claims"),
        ("get", "/claims/{claim_id}"),
        ("get", "/claims/admin/all"),
        ("post", "/claims/{claim_id}/review"),
        ("post", "/claims/{claim_id}/documents"),
        ("get", "/claims/{claim_id}/documents"),
        ("get", "/claims/{claim_id}/documents/{doc_id}/file"),
        ("post", "/claims/{claim_id}/documents/{doc_id}/review"),
        ("post", "/claims/{claim_id}/documents/{doc_id}/recheck"),
    },
    "notification": {
        ("get", "/notifications"),
        ("get", "/notifications/unread-count"),
        ("post", "/notifications/{notification_id}/read"),
        ("post", "/notifications/read-all"),
        ("post", "/internal/notifications"),
    },
    "document": {
        ("post", "/documents"),
        ("get", "/documents"),
        ("get", "/documents/{document_id}"),
        ("get", "/documents/{document_id}/file"),
        ("post", "/documents/{document_id}/versions"),
        ("post", "/documents/{document_id}/reindex"),
        ("post", "/documents/{document_id}/deactivate"),
    },
    "rag": {
        ("post", "/assistant/chat"),
        ("get", "/assistant/conversations/{conversation_id}"),
        ("post", "/assistant/feedback"),
        ("post", "/internal/chunks"),
        ("post", "/internal/documents/{document_id}/deactivate"),
        ("post", "/internal/search"),
    },
}


@pytest.mark.parametrize("service", sorted(EXPECTED))
def test_service_openapi_exposes_documented_endpoints(http, service):
    spec = http.get(f"http://127.0.0.1:{SERVICE_PORTS[service]}/openapi.json").json()
    actual = {(m, p) for p, ops in spec["paths"].items() for m in ops}
    missing = EXPECTED[service] - actual
    assert not missing, f"{service} missing endpoints: {missing}"
    assert ("get", "/health") in actual


@pytest.mark.parametrize("service", sorted(SERVICE_PORTS))
def test_health_reports_database_up(http, service):
    body = http.get(f"http://127.0.0.1:{SERVICE_PORTS[service]}/health").json()
    assert body == {"status": "ok", "service": f"{service}-service", "database": "up"}


def test_error_envelope_shape(http):
    from tests.conftest import API

    r = http.get(f"{API}/catalog/plans/999999")
    assert r.status_code == 404
    err = r.json()["error"]
    assert set(err) >= {"code", "message", "request_id"} and err["code"] == "NOT_FOUND"
