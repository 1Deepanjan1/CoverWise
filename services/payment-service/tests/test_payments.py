import itertools
import uuid

from coverwise_common.testing import auth_header

H = auth_header(5)
_ids = itertools.count(1)
GOOD = "4111 1111 1111 1111"
DECLINE = "4000000000000002"


def _pay(client, policy_id, card=GOOD, key=None, headers=H, **extra):
    body = {
        "policy_id": policy_id,
        "card_number": card,
        "card_expiry": "12/30",
        "card_cvv": "123",
        "card_holder": "Asha Verma",
        **extra,
    }
    return client.post("/payments", json=body, headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex})


def test_successful_payment_activates_policy(client, fake):
    pid = fake.add(next(_ids))
    r = _pay(client, pid)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["status"] == "SUCCESS" and p["activation_status"] == "ACTIVATED"
    assert p["amount"] == 11800.0 and p["card_last4"] == "1111"
    assert fake.activations == [(pid, p["id"])]
    assert "4111111111111111" not in r.text and "123" not in p.values()


def test_amount_cannot_be_supplied_by_client(client, fake):
    pid = fake.add(next(_ids))
    assert _pay(client, pid, amount=1).status_code == 422


def test_request_idempotency_replay(client, fake):
    pid = fake.add(next(_ids))
    key = uuid.uuid4().hex
    first = _pay(client, pid, key=key)
    replay = _pay(client, pid, key=key)
    assert first.status_code == 201 and replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]
    assert len(client.get("/payments", headers=H).json()) >= 1
    other = fake.add(next(_ids))
    assert _pay(client, other, key=key).status_code == 409  # key reuse for different request


def test_policy_level_no_double_charge(client, fake):
    pid = fake.add(next(_ids))
    assert _pay(client, pid).status_code == 201
    r = _pay(client, pid)  # new key, same policy
    assert r.status_code == 409 and r.json()["error"]["code"] == "ALREADY_PAID"


def test_activation_failure_is_recoverable_without_recharge(client, fake):
    pid = fake.add(next(_ids))
    fake.fail_activation = True
    r = _pay(client, pid)
    assert r.status_code == 201
    pay = r.json()
    assert pay["status"] == "SUCCESS" and pay["activation_status"] == "PENDING_ACTIVATION"
    # Paying again with a new key does not create a second charge; it re-attempts activation.
    fake.fail_activation = False
    again = _pay(client, pid)
    assert again.status_code == 200 and again.json()["id"] == pay["id"]
    assert again.json()["activation_status"] == "ACTIVATED"
    payments = [p for p in client.get("/payments", headers=H).json() if p["policy_id"] == pid]
    assert len(payments) == 1


def test_retry_activation_endpoint(client, fake):
    pid = fake.add(next(_ids))
    fake.fail_activation = True
    pay = _pay(client, pid).json()
    fake.fail_activation = False
    r = client.post(f"/payments/{pay['id']}/retry-activation", headers=H)
    assert r.json()["activation_status"] == "ACTIVATED"
    assert client.post(f"/payments/{pay['id']}/retry-activation", headers=auth_header(6)).status_code == 404


def test_declined_card_recorded_and_retry_allowed(client, fake):
    pid = fake.add(next(_ids))
    r = _pay(client, pid, card=DECLINE)
    assert r.status_code == 402 and r.json()["error"]["code"] == "PAYMENT_DECLINED"
    assert _pay(client, pid).status_code == 201  # a later successful payment is allowed
    statuses = sorted(p["status"] for p in client.get("/payments", headers=H).json() if p["policy_id"] == pid)
    assert statuses == ["FAILED", "SUCCESS"]


def test_card_validation(client, fake):
    pid = fake.add(next(_ids))
    assert _pay(client, pid, card="4111111111111112").status_code == 422  # Luhn
    assert _pay(client, pid, card="4012888888881881").status_code == 400  # valid but not a test card
    assert _pay(client, pid, card_expiry="01/20").status_code == 422


def test_ownership_and_state_checks(client, fake):
    pid = fake.add(next(_ids), user_id=99)
    assert _pay(client, pid).status_code == 404
    cancelled = fake.add(next(_ids), status="CANCELLED")
    assert _pay(client, cancelled).status_code == 409


def test_idempotency_key_required_and_auth(client, fake):
    pid = fake.add(next(_ids))
    body = {"policy_id": pid, "card_number": GOOD, "card_expiry": "12/30", "card_cvv": "123", "card_holder": "Asha V"}
    assert client.post("/payments", json=body, headers=H).status_code == 422
    assert client.post("/payments", json=body, headers={"Idempotency-Key": uuid.uuid4().hex}).status_code == 401
    assert client.get("/payments/admin/all", headers=H).status_code == 403
