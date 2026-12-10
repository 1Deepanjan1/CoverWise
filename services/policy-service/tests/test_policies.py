import itertools
from datetime import date

from coverwise_common.testing import auth_header, internal_header

H = auth_header(5)
_ids = itertools.count(100)


def _buy(client, fake, **kw):
    qid = fake.add(next(_ids), **kw)
    return client.post("/policies", json={"quote_id": qid, "insured_name": "Asha Verma"}, headers=H)


def test_create_policy_pending_and_idempotent(client, fake):
    r = _buy(client, fake)
    assert r.status_code == 201, r.text
    p = r.json()
    assert (
        p["status"] == "PENDING_PAYMENT" and p["premium_amount"] == 11800 and p["policy_number"].startswith("CW-HLT-")
    )
    assert p["quote_id"] in fake.used and fake.notifications
    again = client.post("/policies", json={"quote_id": p["quote_id"], "insured_name": "Asha Verma"}, headers=H)
    assert again.status_code == 200 and again.json()["id"] == p["id"]


def test_cannot_use_someone_elses_quote(client, fake):
    qid = fake.add(next(_ids), user_id=99)
    r = client.post("/policies", json={"quote_id": qid, "insured_name": "Asha Verma"}, headers=H)
    assert r.status_code == 404


def test_used_or_expired_quote_rejected(client, fake):
    assert _buy(client, fake, status="USED").status_code == 409
    assert _buy(client, fake, expired=True).status_code == 400


def test_validation(client, fake):
    qid = fake.add(next(_ids))
    r = client.post("/policies", json={"quote_id": qid, "insured_name": "<script>"}, headers=H)
    assert r.status_code == 422
    assert client.post("/policies", json={"quote_id": qid, "insured_name": "Asha"}).status_code == 401


def test_activation_flow_idempotent(client, fake):
    p = _buy(client, fake).json()
    assert client.post(f"/internal/policies/{p['id']}/activate", json={"payment_id": 1}).status_code == 403
    r = client.post(f"/internal/policies/{p['id']}/activate", json={"payment_id": 1}, headers=internal_header())
    assert r.status_code == 200
    active = r.json()
    assert active["status"] == "ACTIVE" and active["start_date"] == date.today().isoformat()
    assert active["end_date"] > active["start_date"]
    r2 = client.post(f"/internal/policies/{p['id']}/activate", json={"payment_id": 1}, headers=internal_header())
    assert r2.status_code == 200 and r2.json()["activated_at"] == active["activated_at"]


def test_travel_policy_uses_trip_days(client, fake):
    p = _buy(client, fake, category="travel", trip_days=10).json()
    a = client.post(f"/internal/policies/{p['id']}/activate", json={"payment_id": 2}, headers=internal_header()).json()
    assert (date.fromisoformat(a["end_date"]) - date.fromisoformat(a["start_date"])).days == 9


def test_cancel_only_pending(client, fake):
    p = _buy(client, fake).json()
    assert client.post(f"/policies/{p['id']}/cancel", headers=H).json()["status"] == "CANCELLED"
    r = client.post(f"/internal/policies/{p['id']}/activate", json={"payment_id": 3}, headers=internal_header())
    assert r.status_code == 409


def test_renewal(client, fake):
    p = _buy(client, fake).json()
    assert client.post(f"/policies/{p['id']}/renew", headers=H).status_code == 409  # not active yet
    client.post(f"/internal/policies/{p['id']}/activate", json={"payment_id": 4}, headers=internal_header())
    r = client.post(f"/policies/{p['id']}/renew", headers=H)
    assert r.status_code == 201 and r.json()["renewal_of"] == p["id"]
    assert client.post(f"/policies/{p['id']}/renew", headers=H).json()["id"] == r.json()["id"]


def test_ownership_and_admin(client, fake):
    p = _buy(client, fake).json()
    assert client.get(f"/policies/{p['id']}", headers=auth_header(6)).status_code == 404
    assert all(x["user_id"] == 5 for x in client.get("/policies", headers=H).json())
    assert client.get("/policies/admin/all", headers=H).status_code == 403
    assert client.get("/policies/admin/all", headers=auth_header(1, "admin")).status_code == 200


def test_policy_number_clash_is_logged_with_evidence(client, fake, monkeypatch, caplog):
    """CI run 9 investigation: a clash on the unique policy_number (not the quote) is logged so it can be told apart
    from a real duplicate-quote conflict. The uniqueness constraint still holds: no second policy gets the number."""
    from app import routes

    monkeypatch.setattr(routes, "_policy_number", lambda category: "CW-HLT-2026-ABC123")
    assert _buy(client, fake).status_code == 201
    with caplog.at_level("WARNING", logger="policy"):
        r = _buy(client, fake)
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT", r.text
    record = next(x for x in caplog.records if x.getMessage() == "policy_create_conflict")
    assert record.policy_number_taken is True and record.quote_policy_exists is False
    numbers = [p["policy_number"] for p in client.get("/policies", headers=H).json()]
    assert numbers.count("CW-HLT-2026-ABC123") == 1
