from coverwise_common.testing import auth_header, internal_header


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_profile_lazy_create_and_update(client):
    h = auth_header(10, email="ten@example.test")
    r = client.get("/customers/me", headers=h)
    assert r.status_code == 200 and r.json()["user_id"] == 10
    r = client.put(
        "/customers/me",
        headers=h,
        json={"phone": "9876543210", "city": "Pune <b>", "pincode": "411001", "gender": "female"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["city"] == "Pune" and r.json()["pincode"] == "411001"


def test_profile_validation(client):
    h = auth_header(11)
    assert client.put("/customers/me", headers=h, json={"pincode": "12"}).status_code == 422
    assert client.put("/customers/me", headers=h, json={"date_of_birth": "2020-01-01"}).status_code == 422
    assert client.put("/customers/me", headers=h, json={"user_id": 99}).status_code == 422


def test_profiles_are_isolated(client):
    client.put("/customers/me", headers=auth_header(20), json={"city": "Chennai"})
    r = client.get("/customers/me", headers=auth_header(21))
    assert r.json()["user_id"] == 21 and r.json()["city"] is None


def test_admin_list_and_rbac(client):
    assert client.get("/customers", headers=auth_header(1, "admin")).status_code == 200
    assert client.get("/customers", headers=auth_header(2)).status_code == 403
    assert client.get("/customers").status_code == 401


def test_internal_create_requires_token(client):
    body = {"user_id": 30, "full_name": "Neha Rao", "email": "neha@example.test"}
    assert client.post("/internal/customers", json=body).status_code == 403
    r = client.post("/internal/customers", json=body, headers=internal_header())
    assert r.status_code == 201 and r.json()["full_name"] == "Neha Rao"
    # idempotent
    assert client.post("/internal/customers", json=body, headers=internal_header()).json()["id"] == r.json()["id"]
