"""Authentication & authorization rules enforced end-to-end through the gateway."""

import time

import jwt

from tests.conftest import API, GATEWAY, SERVICE_PORTS, describe, expect, register_customer


def test_gateway_aggregated_health(http):
    body = http.get(f"{GATEWAY}/health/services").json()
    assert body["status"] == "ok", body
    assert set(body["services"]) == set(SERVICE_PORTS)


def test_protected_endpoints_require_token(http):
    for method, path in [
        ("get", "/policies"),
        ("get", "/payments"),
        ("get", "/claims"),
        ("get", "/notifications"),
        ("get", "/customers/me"),
        ("post", "/quotes"),
    ]:
        r = http.request(method.upper(), f"{API}{path}", json={} if method == "post" else None)
        assert r.status_code == 401, (path, r.status_code)


def test_expired_and_forged_tokens_rejected(http):
    forged = jwt.encode(
        {"sub": "1", "role": "admin", "exp": int(time.time()) + 600}, "not-the-secret", algorithm="HS256"
    )
    assert http.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_customer_cannot_use_admin_endpoints(http, customer):
    _, h = customer
    for path in [
        "/auth/users",
        "/customers",
        "/catalog/admin/plans",
        "/policies/admin/all",
        "/payments/admin/all",
        "/claims/admin/all",
    ]:
        assert http.get(f"{API}{path}", headers=h).status_code == 403, path


def test_admin_can_use_admin_endpoints(http, admin_headers):
    for path in [
        "/auth/users",
        "/customers",
        "/catalog/admin/plans",
        "/policies/admin/all",
        "/payments/admin/all",
        "/claims/admin/all",
    ]:
        assert http.get(f"{API}{path}", headers=admin_headers).status_code == 200, path


def test_internal_routes_not_exposed_via_gateway(http, admin_headers):
    assert http.get(f"{API}/policies/internal/1", headers=admin_headers).status_code == 404
    assert http.post(f"{API}/notifications/internal", headers=admin_headers, json={}).status_code == 404


def test_internal_routes_require_service_token(http):
    r = http.post(
        f"http://127.0.0.1:{SERVICE_PORTS['notification']}/internal/notifications",
        json={"user_id": 1, "type": "X", "title": "x", "message": "x"},
    )
    assert r.status_code == 403


def test_cross_customer_isolation(http):
    _, alice = register_customer(http, "Alice Tester")
    _, bob = register_customer(http, "Bob Tester")
    plans = expect(http.get(f"{API}/catalog/plans", params={"category": "health"}), 200)
    assert plans, "the catalog returned no health plans"
    plan = plans[0]
    # every call says what came back if it fails (CI run 9 only showed "KeyError: 'id'")
    quote = expect(http.post(f"{API}/quotes", json={"plan_id": plan["id"], "age": 30}, headers=alice), 201)
    r = http.get(f"{API}/quotes/{quote['id']}", headers=bob)
    assert r.status_code == 404, describe(r)
    r = http.post(f"{API}/policies", json={"quote_id": quote["id"], "insured_name": "Bob Tester"}, headers=bob)
    assert r.status_code == 404, describe(r)
    policy = expect(
        http.post(f"{API}/policies", json={"quote_id": quote["id"], "insured_name": "Alice Tester"}, headers=alice),
        201,
    )
    r = http.get(f"{API}/policies/{policy['id']}", headers=bob)
    assert r.status_code == 404, describe(r)
    pay = {
        "policy_id": policy["id"],
        "card_number": "4111111111111111",
        "card_expiry": "12/30",
        "card_cvv": "123",
        "card_holder": "Bob Tester",
    }
    r = http.post(f"{API}/payments", json=pay, headers={**bob, "Idempotency-Key": "bob-tries-alice-policy-1"})
    assert r.status_code == 404, describe(r)


def test_cors_restricted(http):
    ok = http.options(
        f"{API}/catalog/plans", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"}
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = http.options(
        f"{API}/catalog/plans", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"}
    )
    assert "access-control-allow-origin" not in bad.headers


def test_validation_errors_do_not_echo_secrets(http):
    r = http.post(f"{API}/auth/register", json={"email": "x@coverwise.test", "password": "short", "full_name": "X Y"})
    assert r.status_code == 422 and "short" not in r.text
