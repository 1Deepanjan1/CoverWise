"""KYC document protection: encryption at rest, no original file names, retention purge, audit log, simulated
labelling. All documents are fictional (tests/kyc_docs.py)."""

import base64
import itertools
import logging
from datetime import timedelta

import pytest
from kyc_docs import PAN, pan_lines, text_pdf

from app import kyc_checks, kyc_routes
from app.database import database
from app.models import KycSubmission
from coverwise_common.crypto import FileCipher, is_encrypted
from coverwise_common.testing import auth_header

ADMIN = auth_header(1, "admin")
_ids = itertools.count(900)


def _submitted(client, filename="ASHA_VERMA_PAN_ZZQPV4821K.pdf", number=None):
    uid = next(_ids)
    h = auth_header(uid)
    client.put("/customers/me", json={"full_name": "Asha Verma", "date_of_birth": "1990-08-15"}, headers=h)
    r = client.post(
        "/customers/me/kyc",
        files={"file": (filename, text_pdf(pan_lines(number=number)), "application/pdf")},
        data={"doc_type": "PAN", "consent": "true"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return h, r.json()["id"]


def _row(sub_id) -> KycSubmission:
    with database.SessionLocal() as db:
        return db.get(KycSubmission, sub_id)


def test_files_are_encrypted_at_rest_and_decrypted_on_download(client):
    h, sub_id = _submitted(client)
    row = _row(sub_id)
    raw = kyc_routes.get_store().get(row.storage_key)
    assert is_encrypted(raw) and b"%PDF" not in raw and b"VERMA" not in raw
    download = client.get(f"/customers/kyc/{sub_id}/file", headers=h)
    assert download.status_code == 200 and download.content.startswith(b"%PDF")


def test_encrypted_file_is_bound_to_its_storage_key():
    cipher = FileCipher(b"k" * 32)
    blob = cipher.encrypt(b"fictional document", "kyc/1/a.pdf")
    assert cipher.decrypt(blob, "kyc/1/a.pdf") == b"fictional document"
    with pytest.raises(Exception):  # noqa: B017 - InvalidTag: moved to another path or tampered with
        cipher.decrypt(blob, "kyc/2/b.pdf")
    with pytest.raises(Exception):  # noqa: B017
        FileCipher(b"x" * 32).decrypt(blob, "kyc/1/a.pdf")


def test_explicit_encryption_key_is_used(monkeypatch):
    key = base64.b64encode(b"z" * 32).decode()
    monkeypatch.setenv("KYC_ENCRYPTION_KEY", key)
    blob = FileCipher.from_env().encrypt(b"x", "k")
    assert FileCipher(b"z" * 32).decrypt(blob, "k") == b"x"


def test_original_file_name_is_never_kept(client):
    h, sub_id = _submitted(client, filename="ASHA_VERMA_PAN_ZZQPV4821K.pdf")
    body = client.get("/customers/me/kyc", headers=h).json()
    assert body["submissions"][0]["filename"] == "pan.pdf"
    assert "ZZQPV4821K" not in str(body) and "VERMA_PAN" not in str(body)
    assert client.get(f"/customers/kyc/{sub_id}/file", headers=h).headers["content-disposition"] == (
        'attachment; filename="pan.pdf"'
    )


def test_retention_deletes_files_and_ocr_text_but_keeps_the_decision(client, notifications):
    h, sub_id = _submitted(client, number=PAN.replace("ZZ", "ZY"))
    r = client.post(f"/customers/kyc/{sub_id}/review", json={"decision": "REJECTED", "note": "Blurry"}, headers=ADMIN)
    assert r.status_code == 200
    key = _row(sub_id).storage_key
    with database.SessionLocal() as db:
        assert kyc_routes.purge_expired(db) == 0  # not yet expired
        row = db.get(KycSubmission, sub_id)
        row.reviewed_at = kyc_checks.now() - timedelta(days=31)
        db.commit()
    assert client.post("/customers/kyc/retention/run", headers=h).status_code == 403
    assert client.post("/customers/kyc/retention/run", headers=ADMIN).json()["purged"] >= 1
    row = _row(sub_id)
    assert row.storage_key == "" and row.ocr_text_masked is None and row.review_decision == "REJECTED"
    assert row.id_number_hash  # duplicate detection still works
    with pytest.raises(FileNotFoundError):
        kyc_routes.get_store().get(key)
    sub = client.get("/customers/me/kyc", headers=h).json()["submissions"][0]
    assert sub["file_available"] is False and sub["review_decision"] == "REJECTED"
    gone = client.get(f"/customers/kyc/{sub_id}/file", headers=ADMIN)
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "DOCUMENT_DELETED"


def test_open_submissions_are_never_purged(client):
    _, sub_id = _submitted(client, number=PAN.replace("ZZ", "ZX"))
    with database.SessionLocal() as db:
        kyc_routes.purge_expired(db, now=kyc_checks.now() + timedelta(days=3650))
    assert _row(sub_id).storage_key != ""


def test_admin_views_and_downloads_are_audit_logged(client, caplog):
    _, sub_id = _submitted(client, number=PAN.replace("ZZ", "ZW"))
    with caplog.at_level(logging.INFO, logger="customer.kyc"):
        client.get(f"/customers/kyc/{sub_id}", headers=ADMIN)
        client.get(f"/customers/kyc/{sub_id}/file", headers=ADMIN)
    events = [(r.getMessage(), getattr(r, "admin_id", None)) for r in caplog.records]
    assert ("kyc_viewed", 1) in events and ("kyc_file_downloaded", 1) in events


def test_kyc_is_labelled_simulated(client):
    h, _ = _submitted(client, number=PAN.replace("ZZ", "ZV"))
    body = client.get("/customers/me/kyc", headers=h).json()
    assert body["verification_type"] == "SIMULATED"
    assert "not an official government identity verification" in body["disclaimer"]
