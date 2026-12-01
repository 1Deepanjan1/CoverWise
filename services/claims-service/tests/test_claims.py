import itertools
from datetime import date, timedelta

from coverwise_common.testing import auth_header

H = auth_header(5)
ADMIN = auth_header(1, "admin")
_ids = itertools.count(1)


def _claim(client, pid, **kw):
    body = {
        "policy_id": pid,
        "claim_type": "hospitalization",
        "incident_date": (date.today() - timedelta(days=2)).isoformat(),
        "amount_claimed": 45000,
        "description": "Hospitalised for 3 days due to dengue fever.",
        **kw,
    }
    return client.post("/claims", json=body, headers=H)


def test_submit_and_track(client, fake):
    pid = fake.add(next(_ids))
    r = _claim(client, pid)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["status"] == "SUBMITTED" and c["claim_number"].startswith("CLM-")
    assert [e["status"] for e in c["events"]] == ["SUBMITTED"]
    assert client.get(f"/claims/{c['id']}", headers=H).status_code == 200
    assert client.get(f"/claims/{c['id']}", headers=auth_header(6)).status_code == 404
    assert fake.notifications


def test_business_rules(client, fake):
    pid = fake.add(next(_ids))
    assert _claim(client, pid, amount_claimed=900000).status_code == 400  # > sum insured
    future = (date.today() + timedelta(days=1)).isoformat()
    assert _claim(client, pid, incident_date=future).status_code == 400
    before = (date.today() - timedelta(days=60)).isoformat()
    assert _claim(client, pid, incident_date=before).status_code == 400  # before policy start
    pending = fake.add(next(_ids), status="PENDING_PAYMENT")
    assert _claim(client, pending).status_code == 400
    other = fake.add(next(_ids), user_id=99)
    assert _claim(client, other).status_code == 404


def test_duplicate_open_claim(client, fake):
    pid = fake.add(next(_ids))
    assert _claim(client, pid).status_code == 201
    assert _claim(client, pid).status_code == 409


def test_validation_and_sanitization(client, fake):
    pid = fake.add(next(_ids))
    assert _claim(client, pid, claim_type="lottery").status_code == 422
    assert _claim(client, pid, description="short").status_code == 422
    r = _claim(client, pid, claim_type="medical", description="<script>x</script>Doctor visit for fever")
    assert r.status_code == 201 and "<script>" not in r.json()["description"]


def test_admin_review_workflow(client, fake):
    pid = fake.add(next(_ids))
    cid = _claim(client, pid).json()["id"]
    url = f"/claims/{cid}/review"
    assert client.post(url, json={"action": "start_review"}, headers=H).status_code == 403
    assert client.post(url, json={"action": "approve", "amount_approved": 1000}, headers=ADMIN).status_code == 409
    assert client.post(url, json={"action": "start_review"}, headers=ADMIN).json()["status"] == "UNDER_REVIEW"
    assert client.post(url, json={"action": "approve"}, headers=ADMIN).status_code == 400
    assert client.post(url, json={"action": "approve", "amount_approved": 99999}, headers=ADMIN).status_code == 400
    r = client.post(
        url, json={"action": "approve", "amount_approved": 40000, "remarks": "Room rent capped"}, headers=ADMIN
    )
    assert r.status_code == 200
    c = r.json()
    assert c["status"] == "APPROVED" and c["amount_approved"] == 40000
    assert [e["status"] for e in c["events"]] == ["SUBMITTED", "UNDER_REVIEW", "APPROVED"]
    assert client.post(url, json={"action": "reject", "remarks": "x"}, headers=ADMIN).status_code == 409


def test_reject_requires_remarks_and_admin_filter(client, fake):
    pid = fake.add(next(_ids))
    cid = _claim(client, pid, claim_type="accident").json()["id"]
    url = f"/claims/{cid}/review"
    assert client.post(url, json={"action": "reject"}, headers=ADMIN).status_code == 400
    assert (
        client.post(url, json={"action": "reject", "remarks": "Not covered"}, headers=ADMIN).json()["status"]
        == "REJECTED"
    )
    rejected = client.get("/claims/admin/all", params={"status": "REJECTED"}, headers=ADMIN).json()
    assert cid in [c["id"] for c in rejected]
    assert client.get("/claims/admin/all", headers=H).status_code == 403
