import uuid

import jwt

from coverwise_common.testing import auth_header


def _email():
    return f"user-{uuid.uuid4().hex[:8]}@example.test"


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["database"] == "up"


def test_register_login_me(client, recorder):
    email = _email()
    r = client.post("/auth/register", json={"email": email, "password": "Secret123", "full_name": "Ravi Kumar"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["role"] == "customer" and "password_hash" not in body
    assert any(c[2] == "/internal/customers" for c in recorder.calls)

    r = client.post("/auth/login", json={"email": email.upper(), "password": "Secret123"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["role"] == "customer" and "exp" in claims

    r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["email"] == email


def test_password_is_hashed_with_argon2id(client):
    from sqlalchemy import select

    from app.database import database
    from app.models import User

    email = _email()
    client.post("/auth/register", json={"email": email, "password": "Secret123", "full_name": "Hash Check"})
    with database.SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
    assert user.password_hash.startswith("$argon2id$")
    assert "Secret123" not in user.password_hash


def test_duplicate_email_conflict(client):
    email = _email()
    payload = {"email": email, "password": "Secret123", "full_name": "Dup User"}
    assert client.post("/auth/register", json=payload).status_code == 201
    r = client.post("/auth/register", json=payload)
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN"


def test_weak_password_rejected_without_echo(client):
    r = client.post("/auth/register", json={"email": _email(), "password": "abcdefgh", "full_name": "Weak Pw"})
    assert r.status_code == 422
    assert "abcdefgh" not in r.text


def test_unknown_fields_rejected(client):
    r = client.post(
        "/auth/register", json={"email": _email(), "password": "Secret123", "full_name": "Bad Actor", "role": "admin"}
    )
    assert r.status_code == 422


def test_login_wrong_password_generic_message(client):
    r = client.post("/auth/login", json={"email": "demo@example.test", "password": "WrongPass1"})
    assert r.status_code == 401
    assert r.json()["error"]["message"] == "Invalid email or password"
    r2 = client.post("/auth/login", json={"email": "nobody@example.test", "password": "WrongPass1"})
    assert r2.json()["error"]["message"] == "Invalid email or password"


def test_seeded_admin_can_list_users_customer_cannot(client):
    r = client.post("/auth/login", json={"email": "admin@example.test", "password": "AdminTest123"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/auth/users", headers=admin).status_code == 200
    assert client.get("/auth/users", headers=auth_header(99, "customer")).status_code == 403


def test_me_requires_valid_token(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    forged = jwt.encode({"sub": "1", "role": "admin", "exp": 9999999999}, "wrong-secret", algorithm="HS256")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_repeated_failures_lock_the_account_for_everyone(client, monkeypatch):
    from app.routes import failed_logins

    monkeypatch.setenv("LOGIN_MAX_FAILURES", "3")
    email, password = _email(), "Secret123"
    r = client.post("/auth/register", json={"email": email, "password": password, "full_name": "Lock Test"})
    assert r.status_code == 201
    for _ in range(3):
        assert client.post("/auth/login", json={"email": email, "password": "WrongPass1"}).status_code == 401
    locked = client.post("/auth/login", json={"email": email, "password": password})  # even the right password
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "LOGIN_LOCKED"
    assert int(locked.headers["retry-after"]) > 0
    # unknown accounts lock the same way, so lockout doesn't reveal which emails exist
    for _ in range(3):
        client.post("/auth/login", json={"email": "ghost@example.test", "password": "WrongPass1"})
    assert client.post("/auth/login", json={"email": "ghost@example.test", "password": "x1"}).status_code == 429
    failed_logins.reset()
    assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 200


def test_success_clears_earlier_failures(client, monkeypatch):
    monkeypatch.setenv("LOGIN_MAX_FAILURES", "3")
    email, password = _email(), "Secret123"
    client.post("/auth/register", json={"email": email, "password": password, "full_name": "Clear Test"})
    for _ in range(2):
        client.post("/auth/login", json={"email": email, "password": "WrongPass1"})
    assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 200
    for _ in range(2):
        client.post("/auth/login", json={"email": email, "password": "WrongPass1"})
    assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 200
