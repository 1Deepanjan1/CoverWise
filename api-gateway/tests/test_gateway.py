from coverwise_common.testing import auth_header


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_aggregated_health_reports_down_service(client):
    body = client.get("/health/services").json()
    assert body["status"] == "degraded"
    assert body["services"]["notification"]["status"] == "down"
    assert body["services"]["auth"]["status"] == "ok"


def test_public_routes_need_no_token(client, upstream):
    assert client.get("/api/catalog/plans?category=health").status_code == 200
    assert client.post("/api/auth/login", json={"email": "a@b.test", "password": "x"}).status_code == 200
    assert client.get("/api/quotes/compare?plan_ids=1,2").status_code == 200
    req = upstream.requests[0]
    assert req.url.port == 8003 and req.url.path == "/catalog/plans" and req.url.params["category"] == "health"


def test_protected_routes_require_valid_token(client, upstream):
    assert client.get("/api/policies").status_code == 401
    assert client.get("/api/policies", headers={"Authorization": "Bearer junk"}).status_code == 401
    assert client.post("/api/quotes", json={}).status_code == 401
    assert upstream.requests == []
    r = client.get("/api/policies", headers=auth_header(5))
    assert r.status_code == 200
    fwd = upstream.requests[0]
    assert fwd.url.port == 8005 and fwd.headers["authorization"].startswith("Bearer ")
    assert fwd.headers["x-request-id"]


def test_internal_and_unknown_routes_blocked(client, upstream):
    h = auth_header(1, "admin")
    assert client.get("/api/policies/internal/1", headers=h).status_code == 404
    assert client.post("/api/notifications/internal/x", headers=h).status_code == 404
    assert client.get("/api/unknown/x", headers=h).status_code == 404
    assert upstream.requests == []


def test_idempotency_header_forwarded(client, upstream):
    client.post("/api/payments", json={"policy_id": 1}, headers={**auth_header(5), "Idempotency-Key": "abc12345"})
    assert upstream.requests[0].headers["idempotency-key"] == "abc12345"
    assert upstream.requests[0].url.port == 8006


def test_cors_allows_only_configured_origin(client):
    ok = client.options(
        "/api/catalog/plans",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options(
        "/api/catalog/plans",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad.headers
