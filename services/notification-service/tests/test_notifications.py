from coverwise_common.testing import auth_header, internal_header


def _create(client, user_id, title="Hello"):
    body = {"user_id": user_id, "type": "POLICY_ACTIVATED", "title": title, "message": "Your policy is active"}
    return client.post("/internal/notifications", json=body, headers=internal_header())


def test_internal_create_requires_token(client):
    body = {"user_id": 1, "type": "WELCOME", "title": "Hi", "message": "x"}
    assert client.post("/internal/notifications", json=body).status_code == 403
    assert _create(client, 1).status_code == 201


def test_list_unread_and_mark_read(client):
    _create(client, 5, "A")
    _create(client, 5, "B")
    _create(client, 6, "Other user")
    h = auth_header(5)
    items = client.get("/notifications", headers=h).json()
    assert [n["title"] for n in items] == ["B", "A"]
    assert client.get("/notifications/unread-count", headers=h).json()["count"] == 2
    assert client.post(f"/notifications/{items[0]['id']}/read", headers=h).json()["is_read"] is True
    assert client.get("/notifications/unread-count", headers=h).json()["count"] == 1
    client.post("/notifications/read-all", headers=h)
    assert client.get("/notifications/unread-count", headers=h).json()["count"] == 0


def test_cannot_read_other_users_notification(client):
    nid = _create(client, 7).json()["id"]
    assert client.post(f"/notifications/{nid}/read", headers=auth_header(8)).status_code == 404


def test_requires_auth(client):
    assert client.get("/notifications").status_code == 401
