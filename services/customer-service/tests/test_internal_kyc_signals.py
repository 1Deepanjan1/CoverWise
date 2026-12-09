"""Identity inputs for the claims fraud scorer (GET /internal/customers/{user_id}/kyc-signals). Fictional documents.

Counts only: the endpoint never says which other accounts share an ID number or file, and returns no document data.
"""

import itertools
import json

import pytest
from kyc_docs import new_pan, pan_lines, text_pdf
from test_internal_kyc_summary import _customer, _submit

from coverwise_common import ocr
from coverwise_common.testing import auth_header, internal_header

_ids = itertools.count(9500)


@pytest.fixture(autouse=True)
def ocr_engine(monkeypatch):
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    ocr.get_ocr_engine.cache_clear()
    yield
    ocr.get_ocr_engine.cache_clear()


def test_requires_the_internal_token(client):
    assert client.get("/internal/customers/5/kyc-signals").status_code in (401, 403)
    assert client.get("/internal/customers/5/kyc-signals", headers=auth_header(1, "admin")).status_code in (401, 403)


def test_customer_without_kyc(client):
    body = client.get(f"/internal/customers/{next(_ids)}/kyc-signals", headers=internal_header()).json()
    assert body["status"] == "NOT_SUBMITTED" and body["verified"] is False and body["submissions"] == 0
    assert body["id_shared_with_accounts"] == 0 and body["file_shared_with_accounts"] == 0


def test_shared_id_number_is_counted_without_revealing_the_other_account(client):
    pan = new_pan()
    uid_a, a = _customer(client)
    uid_b, b = _customer(client)
    _submit(client, a, text_pdf(pan_lines(number=pan)))
    _submit(client, b, text_pdf(pan_lines(number=pan) + ["Second scan"]))  # different file, same ID number
    body = client.get(f"/internal/customers/{uid_b}/kyc-signals", headers=internal_header()).json()
    assert body["id_shared_with_accounts"] == 1 and body["submissions"] == 1
    assert "ID_IN_USE" in body["latest_finding_codes"]
    text = json.dumps(body)
    for leaked in (pan, pan[-4:], str(uid_a), "Asha", "sha256", "hash"):
        assert leaked not in text, leaked
    assert set(body) == {
        "user_id", "status", "verified", "submissions", "rejected", "id_shared_with_accounts",
        "file_shared_with_accounts", "latest_finding_codes",
    }  # fmt: skip
