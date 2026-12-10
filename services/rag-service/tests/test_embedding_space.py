"""P6: embedding spaces. Vectors from different models (fake hashed vectors, text-embedding-3-small) are never
compared; the index reports documents that still need a reindex; old indexes are migrated; cached answers never
cross a provider switch. Offline: the "real" space is simulated by relabelling, no Azure call is made."""

import pytest
from sqlalchemy import create_engine, text

import coverwise_ai.settings as ai_settings
from app import routes, setup_db, store
from app.database import database
from coverwise_ai.embeddings import EmbeddingMismatch
from coverwise_common.testing import auth_header, internal_header
from tests.conftest import ASTER, index_doc

REAL = "azure:text-embedding-3-small:1536"
CUSTOMER = auth_header(5)


def status(client):
    r = client.get("/internal/index/status", headers=internal_header())
    assert r.status_code == 200
    return r.json()


def test_index_starts_in_the_fake_space_and_is_ready(client):
    s = status(client)
    assert s["current_space"] == ai_settings.FAKE_EMBEDDING_SPACE == "fake:hashed-bow-v1:1536"
    assert s["ready"] is True and s["mixed"] is False and s["stale_documents"] == []
    assert client.get("/internal/index/status").status_code == 403  # internal only


def test_vectors_from_another_space_are_never_compared(client, monkeypatch):
    with database.SessionLocal() as db:
        qvec = [0.0] * 1536
        qvec[0] = 1.0
        before = store.vector_search(db, qvec, store.Filters(visibility=["customer"]), 10)
        assert before  # fake-space chunks are found in the fake space
    monkeypatch.setattr(ai_settings, "embedding_space", lambda: REAL)
    try:
        s = status(client)
        assert s["current_space"] == REAL and s["mixed"] is True and s["ready"] is False
        assert {101, 102, 103} <= set(s["stale_documents"])
        with database.SessionLocal() as db:
            assert store.vector_search(db, qvec, store.Filters(visibility=["customer"]), 10) == []
            ids = [c for c, _ in before]
            assert store.similarities(db, ids, qvec) == {}  # keyword hits get no cross-space similarity
        # a document indexed now is labelled with the new space, and only it is compared
        assert (
            index_doc(client, 120, "Space Test Policy Wording", ASTER, category="health", plan_id=1).status_code == 200
        )
        with database.SessionLocal() as db:
            hits = store.vector_search(db, qvec, store.Filters(visibility=["customer"]), 10)
            chunks = store.load_chunks(db, [c for c, _ in hits])
            assert hits and {c.document_id for c in chunks.values()} == {120}
            assert {c.embedding_space for c in chunks.values()} == {REAL}
        assert 120 not in status(client)["stale_documents"]
    finally:
        client.post("/internal/documents/120/deactivate", headers=internal_header())
        monkeypatch.undo()
    assert status(client)["ready"] is True


def test_wrong_size_embeddings_are_refused(client, monkeypatch):
    class WrongModel:
        def embed(self, texts):
            raise EmbeddingMismatch("expected 1536 dimensions")

    monkeypatch.setattr(routes, "get_embedding_model", lambda: WrongModel())
    r = index_doc(client, 121, "Mismatch Test", [("1. Cover", "cover", "Covers mismatch testing.")])
    assert r.status_code == 502 and r.json()["error"]["code"] == "EMBEDDING_MISMATCH"
    assert 121 not in status(client)["stale_documents"]  # nothing was stored


def test_old_index_is_migrated_with_the_fake_label(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE chunks (id INTEGER PRIMARY KEY, content TEXT)"))
        conn.execute(text("INSERT INTO chunks (id, content) VALUES (1, 'made before P6')"))
    for _ in range(2):  # idempotent: safe on every start
        with engine.begin() as conn:
            setup_db._add_embedding_space(conn, postgres=False)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT embedding_space FROM chunks")).scalar() == ai_settings.FAKE_EMBEDDING_SPACE


def test_cached_answers_never_cross_a_provider_switch(client, monkeypatch):
    q = "What is the initial waiting period under Aster Care Plus?"
    ask = lambda: client.post(  # noqa: E731
        "/assistant/chat", json={"message": q, "stream": False}, headers=CUSTOMER
    ).json()
    assert ask()["cached"] is False and ask()["cached"] is True
    monkeypatch.setattr(ai_settings, "embedding_space", lambda: REAL)
    assert ask()["cached"] is False


@pytest.mark.parametrize(("provider", "model", "space"), [
    ("fake", None, "fake:hashed-bow-v1:1536"),
    ("azure", None, "azure:text-embedding-3-small:1536"),
    ("azure", "text-embedding-3-large", "azure:text-embedding-3-large:1536"),
])  # fmt: skip
def test_embedding_space_names(monkeypatch, provider, model, space):
    monkeypatch.setenv("AI_PROVIDER", provider)
    if model:
        monkeypatch.setenv("AZURE_OPENAI_EMBEDDING_MODEL", model)
    else:
        monkeypatch.delenv("AZURE_OPENAI_EMBEDDING_MODEL", raising=False)
    assert ai_settings.embedding_space() == space
