"""End-to-end customer journey through the gateway:
Register -> Login -> Browse -> Compare -> Quote -> Purchase -> Pay -> Claim -> Track -> Admin review -> Notifications.
"""

import uuid
from datetime import date

from tests.conftest import API, login

CARD = {"card_number": "4111 1111 1111 1111", "card_expiry": "12/30", "card_cvv": "123", "card_holder": "Priya Nair"}


def test_full_customer_journey(http, admin_headers):
    # 1. Register + login
    email = f"journey-{uuid.uuid4().hex[:8]}@coverwise.test"
    password = f"Jrny-{uuid.uuid4().hex[:6]}9"
    r = http.post(f"{API}/auth/register", json={"email": email, "password": password, "full_name": "Priya Nair"})
    assert r.status_code == 201, r.text
    h = login(http, email, password)
    assert http.get(f"{API}/auth/me", headers=h).json()["email"] == email

    # 2. Profile
    r = http.put(
        f"{API}/customers/me", headers=h, json={"city": "Bengaluru", "pincode": "560001", "phone": "9123456780"}
    )
    assert r.status_code == 200 and r.json()["city"] == "Bengaluru"

    # 3. Browse
    cats = http.get(f"{API}/catalog/categories").json()
    assert {c["slug"] for c in cats} == {"health", "life", "motor", "travel"}
    plans = http.get(f"{API}/catalog/plans", params={"category": "health", "sort": "premium_asc"}).json()
    assert len(plans) >= 3

    # 4. Compare
    ids = ",".join(str(p["id"]) for p in plans[:3])
    cmp = http.get(f"{API}/quotes/compare", params={"plan_ids": ids}).json()
    assert len(cmp["plans"]) == 3 and cmp["highlights"]["lowest_premium"] == plans[0]["id"]

    # 5. Quote
    plan = next(p for p in plans if p["min_age"] <= 32 <= p["max_age"])
    r = http.post(f"{API}/quotes", headers=h, json={"plan_id": plan["id"], "age": 32, "members": 2, "term_years": 1})
    assert r.status_code == 201, r.text
    quote = r.json()
    assert quote["total_premium"] > quote["annual_premium"] > 0

    # 6. Purchase (and duplicate purchase returns the same policy)
    body = {"quote_id": quote["id"], "insured_name": "Priya Nair", "nominee_name": "Arjun Nair"}
    r = http.post(f"{API}/policies", headers=h, json=body)
    assert r.status_code == 201, r.text
    policy = r.json()
    assert policy["status"] == "PENDING_PAYMENT" and policy["premium_amount"] == quote["total_premium"]
    dup = http.post(f"{API}/policies", headers=h, json=body)
    assert dup.status_code == 200 and dup.json()["id"] == policy["id"]

    # 7. Pay: declined card first, then success; replay is idempotent; second charge refused
    r = http.post(
        f"{API}/payments",
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
        json={**CARD, "policy_id": policy["id"], "card_number": "4000000000000002"},
    )
    assert r.status_code == 402
    key = uuid.uuid4().hex
    r = http.post(f"{API}/payments", headers={**h, "Idempotency-Key": key}, json={**CARD, "policy_id": policy["id"]})
    assert r.status_code == 201, r.text
    payment = r.json()
    assert payment["status"] == "SUCCESS" and payment["activation_status"] == "ACTIVATED"
    assert payment["amount"] == policy["premium_amount"] and payment["card_last4"] == "1111"
    replay = http.post(
        f"{API}/payments", headers={**h, "Idempotency-Key": key}, json={**CARD, "policy_id": policy["id"]}
    )
    assert replay.status_code == 200 and replay.json()["id"] == payment["id"]
    again = http.post(
        f"{API}/payments", headers={**h, "Idempotency-Key": uuid.uuid4().hex}, json={**CARD, "policy_id": policy["id"]}
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "ALREADY_PAID"

    active = http.get(f"{API}/policies/{policy['id']}", headers=h).json()
    assert active["status"] == "ACTIVE" and active["start_date"] == date.today().isoformat()
    history = http.get(f"{API}/payments", headers=h).json()
    assert sorted(p["status"] for p in history) == ["FAILED", "SUCCESS"]

    # 8. Submit claim
    r = http.post(
        f"{API}/claims",
        headers=h,
        json={
            "policy_id": policy["id"],
            "claim_type": "hospitalization",
            "incident_date": date.today().isoformat(),
            "amount_claimed": 42000,
            "description": "Admitted for 2 days with viral fever and dehydration.",
        },
    )
    assert r.status_code == 201, r.text
    claim = r.json()
    assert claim["status"] == "SUBMITTED"

    # 9. Admin reviews: start review -> approve
    url = f"{API}/claims/{claim['id']}/review"
    assert http.post(url, headers=h, json={"action": "start_review"}).status_code == 403
    assert http.post(url, headers=admin_headers, json={"action": "start_review"}).json()["status"] == "UNDER_REVIEW"
    r = http.post(
        url,
        headers=admin_headers,
        json={"action": "approve", "amount_approved": 40000, "remarks": "Approved after document check"},
    )
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"

    # 10. Customer tracks the claim timeline
    tracked = http.get(f"{API}/claims/{claim['id']}", headers=h).json()
    assert [e["status"] for e in tracked["events"]] == ["SUBMITTED", "UNDER_REVIEW", "APPROVED"]
    assert tracked["amount_approved"] == 40000

    # 11. Notifications generated across services
    types = {n["type"] for n in http.get(f"{API}/notifications", headers=h).json()}
    expected = {
        "WELCOME",
        "POLICY_CREATED",
        "PAYMENT_FAILED",
        "PAYMENT_SUCCESS",
        "POLICY_ACTIVATED",
        "CLAIM_SUBMITTED",
        "CLAIM_UNDER_REVIEW",
        "CLAIM_APPROVED",
    }
    assert expected <= types, expected - types
    assert http.get(f"{API}/notifications/unread-count", headers=h).json()["count"] >= len(expected)


def test_admin_manages_plans(http, admin_headers):
    providers = http.get(f"{API}/catalog/providers").json()
    r = http.post(
        f"{API}/catalog/plans",
        headers=admin_headers,
        json={
            "provider_id": providers[0]["id"],
            "category_slug": "travel",
            "name": "E2E Weekend Saver",
            "base_premium": 499,
            "sum_insured": 1000000,
            "term_years": 1,
            "benefits": ["Medical cover"],
        },
    )
    assert r.status_code == 201, r.text
    plan = r.json()
    assert plan["id"] in [p["id"] for p in http.get(f"{API}/catalog/plans", params={"category": "travel"}).json()]
    http.delete(f"{API}/catalog/plans/{plan['id']}", headers=admin_headers)
    assert plan["id"] not in [p["id"] for p in http.get(f"{API}/catalog/plans", params={"category": "travel"}).json()]
