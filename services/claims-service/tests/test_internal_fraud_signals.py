"""GET /internal/claims/{id}/fraud-signals: the deterministic scorer over real stored data (fictional documents).

Also: the review bundle no longer passes names from NAME_MISMATCH finding messages to the agent.
"""

import itertools
from datetime import date, timedelta

import pytest

from app import clients
from coverwise_common.errors import ApiError
from coverwise_common.testing import auth_header, internal_header
from docs import invoice_lines, text_pdf

_ids = itertools.count(7000)
_users = itertools.count(70_000)  # a fresh customer per scenario: claim history must not leak between tests


def _customer():
    uid = next(_users)
    return uid, auth_header(uid)


@pytest.fixture()
def kyc(monkeypatch):
    state = {"status": "VERIFIED", "id_shared_with_accounts": 0, "file_shared_with_accounts": 0}

    def get_kyc_signals(user_id, request_id=None):
        if state.get("down"):
            raise ApiError(503, "The customer service is unavailable")
        return {"user_id": user_id, "latest_finding_codes": [], **state}

    monkeypatch.setattr(clients, "get_kyc_signals", get_kyc_signals)
    return state


def _claim(client, fake, customer=None, amount=45000, days_ago=3):
    user_id, headers = customer or _customer()
    pid = fake.add(next(_ids), user_id=user_id)
    body = {
        "policy_id": pid,
        "claim_type": "hospitalization",
        "incident_date": (date.today() - timedelta(days=days_ago)).isoformat(),
        "amount_claimed": amount,
        "description": "Fictional hospital stay (fraud scorer test).",
    }
    r = client.post("/claims", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return {**r.json(), "headers": headers}


def _upload(client, claim, lines, name="invoice.pdf"):
    r = client.post(
        f"/claims/{claim['id']}/documents",
        files={"file": (name, text_pdf(lines), "application/octet-stream")},
        data={"doc_type": "invoice"},
        headers=claim["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


def _signals(client, claim):
    r = client.get(f"/internal/claims/{claim['id']}/fraud-signals", headers=internal_header())
    assert r.status_code == 200, r.text
    return r.json()


def test_needs_the_internal_token_and_is_read_only(client, fake, kyc):
    claim = _claim(client, fake)
    url = f"/internal/claims/{claim['id']}/fraud-signals"
    assert client.get(url).status_code in (401, 403)
    assert client.get(url, headers=auth_header(1, "admin")).status_code in (401, 403)
    assert client.get("/internal/claims/999999/fraud-signals", headers=internal_header()).status_code == 404
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(url, headers=internal_header()).status_code == 405
    before = client.get(f"/claims/{claim['id']}", headers=claim["headers"]).json()
    for _ in range(3):
        _signals(client, claim)
    after = client.get(f"/claims/{claim['id']}", headers=claim["headers"]).json()
    assert after == before  # same status, same timeline: the score never changes a claim


def test_ordinary_claim_with_matching_bill(client, fake, kyc):
    claim = _claim(client, fake)
    _upload(client, claim, invoice_lines(number=f"OK-INV-{next(_ids)}"))
    body = _signals(client, claim)
    # the fake policy started 30 days ago, so the only signal is the (weak) early-claim one
    assert {s["code"] for s in body["signals"]} == {"EARLY_CLAIM"}
    assert body["band"] == "LOW" and body["score"] == 20 and body["unavailable"] == []
    assert body["claim_status"] == "SUBMITTED" and body["advisory"] is True
    assert "sha256" not in str(body) and "Asha Verma" not in str(body)


def test_same_invoice_in_another_customers_claim_is_high_risk(client, fake, kyc):
    number = f"DUP-INV-{next(_ids)}"
    first = _claim(client, fake)
    _upload(client, first, invoice_lines(number=number))
    second = _claim(client, fake)  # another customer
    _upload(client, second, invoice_lines(number=number) + ["Copy"], name="bill.pdf")  # new file, same invoice
    body = _signals(client, second)
    dup = next(s for s in body["signals"] if s["code"] == "DUPLICATE_INVOICE_OTHER_CUSTOMER")
    assert first["claim_number"] in dup["reason"] and dup["points"] == 65 and dup["next_step"]
    assert body["band"] == "HIGH"
    assert client.get(f"/claims/{second['id']}", headers=second["headers"]).json()["status"] == "SUBMITTED"


def test_reused_file_inflated_amount_and_frequent_claims(client, fake, kyc):
    lines = invoice_lines(number=f"RE-INV-{next(_ids)}", amount="20,000.00")
    customer = _customer()
    earlier = [_claim(client, fake, customer, days_ago=d, amount=20000) for d in (28, 20, 10)]
    _upload(client, earlier[0], lines)
    claim = _claim(client, fake, customer, days_ago=2, amount=45000)
    _upload(client, claim, lines)  # identical file
    found = {s["code"]: s for s in _signals(client, claim)["signals"]}
    assert found["DUPLICATE_FILE_SAME_CUSTOMER"]["points"] == 45
    assert found["FREQUENT_CLAIMS"]["points"] == 20  # 3 other claims in 12 months
    assert found["CLAIM_EXCEEDS_BILLED"]["points"] == 30  # 45,000 claimed on a 20,000 bill


def test_kyc_and_policy_outages_are_reported_as_unavailable(client, fake, kyc, monkeypatch):
    claim = _claim(client, fake)
    kyc["down"] = True
    monkeypatch.setattr(clients, "get_policy", lambda *a, **k: (_ for _ in ()).throw(ApiError(503, "down")))
    body = _signals(client, claim)
    assert body["unavailable"] == ["policy", "kyc"] and body["band"] == "LOW"
    assert any("check them manually" in a for a in body["recommended_actions"])


def test_shared_identity_is_scored(client, fake, kyc):
    kyc.update(status="UNDER_REVIEW", id_shared_with_accounts=1)
    found = {s["code"] for s in _signals(client, _claim(client, fake))["signals"]}
    assert {"KYC_IDENTITY_SHARED", "KYC_NOT_VERIFIED"} <= found


def test_review_bundle_does_not_pass_names_from_finding_messages(client, fake, kyc):
    claim = _claim(client, fake)  # insured person: Asha Verma
    _upload(client, claim, invoice_lines(name="Rahul Mehta", number=f"NM-INV-{next(_ids)}"))
    bundle = client.get(f"/internal/claims/{claim['id']}/review-bundle", headers=internal_header()).json()
    finding = next(f for f in bundle["documents"][0]["findings"] if f["code"] == "NAME_MISMATCH")
    assert finding["message"] == "The name on the document does not match the insured person."
    assert "Rahul" not in str(bundle) and "Asha" not in str(bundle)
    assert "DOCUMENT_NAME_MISMATCH" in {s["code"] for s in _signals(client, claim)["signals"]}
