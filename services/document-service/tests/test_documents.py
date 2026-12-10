import io

from pypdf import PdfWriter

from app.chunker import chunk_document, is_heading, section_type
from coverwise_common.errors import ApiError
from coverwise_common.testing import auth_header
from tests.conftest import pdf_bytes

ADMIN = auth_header(1, "admin")
CUSTOMER = auth_header(5)


def upload(client, name, data=None, headers=ADMIN, **fields):
    form = {"title": fields.pop("title", name), "doc_type": fields.pop("doc_type", "policy_wording"), **fields}
    files = {"file": (name, data if data is not None else pdf_bytes(name), "application/pdf")}
    return client.post("/documents", data=form, files=files, headers=headers)


def blank_pdf() -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_upload_requires_admin(client):
    assert upload(client, "aster-care-plus-policy-wording.pdf", headers=CUSTOMER).status_code == 403
    assert upload(client, "aster-care-plus-policy-wording.pdf", headers={}).status_code == 401


def test_upload_extracts_chunks_and_tags_sections(client, rag):
    r = upload(
        client,
        "aster-care-plus-policy-wording.pdf",
        title="Aster Care Plus Policy Wording",
        category="health",
        plan_id="1",
        provider="Aster Health Assurance",
    )
    assert r.status_code == 202, r.text
    doc = client.get(f"/documents/{r.json()['id']}", headers=ADMIN).json()
    v = doc["versions"][-1]
    assert v["status"] == "INDEXED" and v["chunk_count"] > 3 and v["page_count"] >= 1
    assert doc["current_version"] == 1
    payload = rag.payloads[-1]
    assert payload["plan_id"] == 1 and payload["visibility"] == "customer"
    types = {c["section_type"] for c in payload["chunks"]}
    assert {"waiting_period", "exclusion", "claims", "cover"} <= types
    waiting = next(c for c in payload["chunks"] if c["section_type"] == "waiting_period")
    assert "2 years" in waiting["content"] and waiting["section"].startswith("4.")


def test_rejects_non_pdf_and_oversize(client):
    assert upload(client, "notes.pdf", data=b"hello, not a pdf").status_code == 400
    big = b"%PDF-1.4\n" + b"0" * (20 * 1024 * 1024)
    r = upload(client, "big.pdf", data=big)
    assert r.status_code == 413
    assert upload(client, "meridian-car-secure-policy-wording.pdf", title="no").status_code == 422  # title too short


def test_duplicate_upload_conflict(client):
    assert upload(client, "kestrel-asia-explorer-policy-wording.pdf").status_code == 202
    r = upload(client, "kestrel-asia-explorer-policy-wording.pdf")
    assert r.status_code == 409 and r.json()["error"]["code"] == "DUPLICATE_DOCUMENT"


def test_visibility_rules(client):
    internal = upload(
        client, "internal-claims-assessment-guidelines.pdf", doc_type="internal_guideline", visibility="admin"
    ).json()
    public = upload(client, "coverwise-claims-guide.pdf", doc_type="claims_guide").json()
    ids = [d["id"] for d in client.get("/documents", headers=CUSTOMER).json()]
    assert public["id"] in ids and internal["id"] not in ids
    assert client.get(f"/documents/{internal['id']}", headers=CUSTOMER).status_code == 404
    assert client.get(f"/documents/{internal['id']}/file", headers=CUSTOMER).status_code == 404
    f = client.get(f"/documents/{public['id']}/file", headers=CUSTOMER)
    assert f.status_code == 200 and f.headers["content-type"] == "application/pdf" and f.content.startswith(b"%PDF")
    assert f.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/documents/{internal['id']}/file", headers=ADMIN).status_code == 200
    assert client.get("/documents", headers={}).status_code == 401


def test_scanned_pdf_fails_with_clear_message(client):
    r = upload(client, "scan.pdf", data=blank_pdf(), title="Scanned brochure")
    v = client.get(f"/documents/{r.json()['id']}", headers=ADMIN).json()["versions"][-1]
    assert v["status"] == "FAILED" and "No extractable text" in v["error"]


def test_index_failure_marks_version_failed(client, rag):
    rag.error = ApiError(503, "The rag service is unavailable")
    r = upload(client, "solace-smart-term-policy-wording.pdf")
    v = client.get(f"/documents/{r.json()['id']}", headers=ADMIN).json()["versions"][-1]
    assert v["status"] == "FAILED" and v["error"].startswith("Indexing failed")


def test_new_version_reindex_and_deactivate(client, rag):
    doc = upload(client, "northwind-isecure-term-policy-wording.pdf").json()
    r = client.post(
        f"/documents/{doc['id']}/versions",
        headers=ADMIN,
        files={"file": ("v2.pdf", pdf_bytes("northwind-legacy-max-policy-wording.pdf"), "application/pdf")},
    )
    assert r.status_code == 202
    after = client.get(f"/documents/{doc['id']}", headers=ADMIN).json()
    assert after["current_version"] == 2 and len(after["versions"]) == 2
    assert client.post(f"/documents/{doc['id']}/reindex", headers=ADMIN).status_code == 202
    assert client.post(f"/documents/{doc['id']}/deactivate", headers=CUSTOMER).status_code == 403
    d = client.post(f"/documents/{doc['id']}/deactivate", headers=ADMIN).json()
    assert d["is_active"] is False and rag.deactivated == [doc["id"]]
    assert client.get(f"/documents/{doc['id']}", headers=CUSTOMER).status_code == 404


def test_chunker_headings_types_and_windows():
    assert is_heading("4. Waiting periods") and is_heading("4.2 Maternity cover") and is_heading("EXCLUSIONS")
    assert not is_heading("Pre-existing diseases are covered after 2 years.")
    assert section_type("6. Exclusions", "") == "exclusion"
    assert section_type("7. How to make a claim", "") == "claims"
    long_text = " ".join(f"Clause {i} explains a benefit in detail and is fairly long." for i in range(400))
    chunks = chunk_document(["1. Benefits\n" + long_text])
    assert len(chunks) > 3
    assert all(len(c["content"]) <= 3200 for c in chunks)
    first_tail = chunks[0]["content"][-60:]
    assert first_tail.split()[-1] in chunks[1]["content"]  # overlap carried into the next chunk
    assert all(c["section"] == "1. Benefits" and c["section_type"] == "cover" for c in chunks)


def test_title_only_cover_block_is_not_a_chunk():
    chunks = chunk_document(["Aster Care Plus Policy Wording\nAster Health · version 2026.1\n1. Cover\nCovers X."])
    assert [c["section"] for c in chunks] == ["1. Cover"]
    long_intro = "This guide explains the policy in plain words. " * 6
    assert chunk_document([long_intro + "\n1. Cover\nCovers X."])[0]["section"] == "Overview"


def test_index_status_is_admin_only_and_passes_rag_counts_through(client, monkeypatch):
    from app import clients

    status = {"current_space": "fake:hashed-bow-v1:1536", "spaces": {}, "stale_documents": [], "mixed": False}
    monkeypatch.setattr(clients, "index_status", lambda request_id=None: status)
    assert client.get("/documents/index-status").status_code == 401
    assert client.get("/documents/index-status", headers=CUSTOMER).status_code == 403
    r = client.get("/documents/index-status", headers=ADMIN)
    assert r.status_code == 200 and r.json() == status
