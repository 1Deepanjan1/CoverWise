"""Read-only review bundle for the agent-service (GET /internal/claims/{id}/review-bundle)."""

import itertools
from datetime import date, timedelta

from coverwise_common.testing import auth_header, internal_header
from docs import invoice_lines, text_pdf

H = auth_header(5)
ADMIN = auth_header(1, "admin")
_ids = itertools.count(5000)


def _claim(client, fake, description="Hospitalised for 3 days due to dengue fever (fictional)."):
    pid = fake.add(next(_ids))
    body = {
        "policy_id": pid,
        "claim_type": "hospitalization",
        "incident_date": (date.today() - timedelta(days=3)).isoformat(),
        "amount_claimed": 45000,
        "description": description,
    }
    r = client.post("/claims", json=body, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_bundle_needs_the_internal_token(client, fake):
    claim = _claim(client, fake)
    url = f"/internal/claims/{claim['id']}/review-bundle"
    assert client.get(url).status_code in (401, 403)
    assert client.get(url, headers=ADMIN).status_code in (401, 403)  # a user token is not enough
    assert client.get(url, headers={"X-Internal-Token": "wrong"}).status_code in (401, 403)
    assert client.get("/internal/claims/999999/review-bundle", headers=internal_header()).status_code == 404


def test_bundle_reuses_the_document_checks_and_minimises_data(client, fake):
    claim = _claim(client, fake, description="Dengue fever. Call me on 9876543210 or asha@example.test (fictional).")
    up = client.post(
        f"/claims/{claim['id']}/documents",
        # unique invoice number: the default one is used by other tests and would (correctly) be flagged as a duplicate
        files={
            "file": ("invoice.pdf", text_pdf(invoice_lines(number=f"RB-INV-{next(_ids)}")), "application/octet-stream")
        },
        data={"doc_type": "invoice"},
        headers=H,
    )
    assert up.status_code == 201, up.text
    r = client.get(f"/internal/claims/{claim['id']}/review-bundle", headers=internal_header())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["claim"]["claim_number"] == claim["claim_number"] and body["claim"]["status"] == "SUBMITTED"
    assert body["summary"]["overall"] == "CHECKS_PASSED" and body["summary"]["documents"] == 1
    doc = body["documents"][0]
    assert doc["verification_status"] == "CHECKS_PASSED" and doc["extracted"]["amount"] == 45000.0
    assert set(doc["extracted"]) == {"invoice_number", "date", "amount", "provider"}  # no patient name
    text = r.text
    for leaked in ("ocr_text", "storage_key", "sha256", "Asha Verma", "9876543210", "asha@example.test"):
        assert leaked not in text, leaked
    desc = body["claim"]["description"]
    assert desc["untrusted"] is True and desc["pii_masked"] is True
    assert [e["status"] for e in body["events"]][0] == "SUBMITTED"


def test_bundle_is_read_only(client, fake):
    claim = _claim(client, fake)
    before = client.get(f"/claims/{claim['id']}", headers=H).json()
    for _ in range(3):
        client.get(f"/internal/claims/{claim['id']}/review-bundle", headers=internal_header())
    after = client.get(f"/claims/{claim['id']}", headers=H).json()
    assert before == after
    url = f"/internal/claims/{claim['id']}/review-bundle"
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(url, headers=internal_header()).status_code == 405
