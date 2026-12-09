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


def test_ai_routes_require_token_and_reach_new_services(client, upstream):
    assert client.post("/api/assistant/chat", json={"message": "hi"}).status_code == 401
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers=auth_header(5)).status_code == 200
    assert upstream.requests[-1].url.port == 8009
    assert client.post("/api/assistant/internal/search", headers=auth_header(1, "admin")).status_code == 404


def test_ai_routes_can_be_switched_off(client, upstream, monkeypatch):
    # Container deployments without the document/rag services set GATEWAY_AI_ROUTES=false.
    monkeypatch.setenv("GATEWAY_AI_ROUTES", "false")
    assert client.get("/api/documents", headers=auth_header(5)).status_code == 404
    assert client.post("/api/assistant/chat", json={"message": "hi"}, headers=auth_header(5)).status_code == 404
    assert upstream.requests == []
    services = client.get("/health/services").json()["services"]
    assert "document" not in services and "rag" not in services and "claims" in services
    assert client.get("/api/policies", headers=auth_header(5)).status_code == 200


def test_chat_is_streamed_through(client, upstream):
    r = client.post("/api/assistant/chat", json={"message": "hi"}, headers=auth_header(5))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert "event: done" in r.text and r.headers["x-accel-buffering"] == "no"
    assert upstream.requests[-1].url.port == 8010


def test_body_limits_per_route(client):
    big = b"x" * 2_000_000
    h = {**auth_header(1, "admin"), "content-type": "application/octet-stream"}
    assert client.post("/api/claims", content=big, headers=h).status_code == 413
    assert client.post("/api/documents", content=big, headers=h).status_code == 200
    assert client.post("/api/documents", content=b"x" * 21_500_000, headers=h).status_code == 413
    # claim supporting documents: one 5 MB file per request, nothing larger; other claim routes stay at 1 MB
    assert client.post("/api/claims/7/documents", content=b"x" * 5_400_000, headers=h).status_code == 200
    r = client.post("/api/claims/7/documents", content=b"x" * 6_500_000, headers=h)
    assert r.status_code == 413 and "5 MB" in r.json()["error"]["message"]
    assert client.post("/api/claims/7/review", content=big, headers=h).status_code == 413
    # KYC: one identity document of up to 5 MB; the rest of the customer API stays at 1 MB
    assert client.post("/api/customers/me/kyc", content=b"x" * 5_400_000, headers=h).status_code == 200
    assert client.post("/api/customers/me/kyc", content=b"x" * 6_500_000, headers=h).status_code == 413
    assert client.put("/api/customers/me", content=big, headers=h).status_code == 413


def test_download_headers_pass_through_but_not_cookies(client):
    r = client.get("/api/documents/1/file", headers=auth_header(5))
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "set-cookie" not in r.headers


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


def test_security_headers_on_every_response(client):
    r = client.get("/api/catalog/plans")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    assert "camera=()" in r.headers["permissions-policy"]
    assert client.get("/api/policies").headers["x-frame-options"] == "DENY"  # errors too


def test_login_is_rate_limited_per_ip(client, upstream, monkeypatch):
    monkeypatch.setenv("RATE_LIMITS", "login=3/60")
    for _ in range(3):
        assert client.post("/api/auth/login", json={"email": "a@b.test", "password": "x"}).status_code == 200
    r = client.post("/api/auth/login", json={"email": "a@b.test", "password": "x"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(r.headers["retry-after"]) <= 60
    assert len(upstream.requests) == 3  # the blocked attempt never reached auth-service
    assert client.get("/api/catalog/plans").status_code == 200  # other routes are unaffected


def test_forwarded_for_only_trusted_from_known_proxies(monkeypatch):
    from coverwise_common.ratelimit import client_ip, trusted_networks

    nets = trusted_networks()
    assert client_ip("203.0.113.9", "198.51.100.1", nets) == "203.0.113.9"  # direct client can't choose a bucket
    assert client_ip("127.0.0.1", "198.51.100.1", nets) == "198.51.100.1"  # behind our Nginx
    assert client_ip("127.0.0.1", "198.51.100.7, 127.0.0.2", nets) == "198.51.100.7"  # skip our own hops
    assert client_ip("127.0.0.1", "203.0.113.5, 198.51.100.7", nets) == "198.51.100.7"  # left-most are client-set
    assert client_ip("127.0.0.1", "not-an-ip", nets) == "127.0.0.1"  # junk never becomes a bucket key
    # Docker bridge peers are not trusted by default (published ports can make outside clients look like this)
    assert client_ip("172.18.0.1", "198.51.100.1", nets) == "172.18.0.1"
    bridge = trusted_networks("127.0.0.0/8,172.16.0.0/12")  # production overlay, gateway bound to 127.0.0.1
    assert client_ip("172.18.0.1", "198.51.100.1", bridge) == "198.51.100.1"


def test_chat_and_uploads_limited_per_user(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMITS", "chat=2/60,upload=1/600")
    for _ in range(2):
        assert client.post("/api/assistant/chat", json={"message": "hi"}, headers=auth_header(5)).status_code == 200
    assert client.post("/api/assistant/chat", json={"message": "hi"}, headers=auth_header(5)).status_code == 429
    assert client.post("/api/assistant/chat", json={"message": "hi"}, headers=auth_header(6)).status_code == 200
    h = {**auth_header(5), "content-type": "application/octet-stream"}
    assert client.post("/api/customers/me/kyc", content=b"x", headers=h).status_code == 200
    assert client.post("/api/claims/7/documents", content=b"x", headers=h).status_code == 429
    assert client.get("/api/claims/7/documents", headers=h).status_code == 200  # reading is not an upload


def test_rate_limits_can_be_switched_off(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMITS", "login=1/60")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    for _ in range(3):
        assert client.post("/api/auth/login", json={"email": "a@b.test", "password": "x"}).status_code == 200


def test_agent_routes_go_to_the_agent_service_and_follow_the_ai_switch(client, upstream, monkeypatch):
    assert client.get("/api/agents/runs").status_code == 401  # a login is always required
    assert client.get("/api/agents/runs", headers=auth_header(1, "admin")).status_code == 200
    assert upstream.requests[-1].url.port == 8011
    assert client.get("/api/agents/internal/anything", headers=auth_header(1, "admin")).status_code == 404
    assert "agent" in client.get("/health/services").json()["services"]
    monkeypatch.setenv("GATEWAY_AI_ROUTES", "false")
    assert client.get("/api/agents/runs", headers=auth_header(1, "admin")).status_code == 404
    assert "agent" not in client.get("/health/services").json()["services"]


def test_support_agent_messages_share_the_chat_rate_limit():
    from app.main import rate_rules

    assert rate_rules("POST", "agents/support/messages") == ["default", "chat"]
    assert rate_rules("POST", "agents/cases") == ["default"]
