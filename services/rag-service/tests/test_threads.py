"""P7: assistant threads are deleted for "Clear chat history" and after the retention period."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import threads
from app.database import database
from app.models import Conversation, Feedback, Message
from coverwise_common.testing import auth_header, internal_header


def _thread(cid: str, user_id: int, age_days: int = 0) -> None:
    when = datetime.now(UTC) - timedelta(days=age_days)
    with database.SessionLocal() as db:
        db.add(Conversation(id=cid, user_id=user_id, created_at=when, updated_at=when))
        db.flush()
        q = Message(conversation_id=cid, role="user", content="waiting period?", created_at=when)
        a = Message(conversation_id=cid, role="assistant", content="30 days [1]", created_at=when)
        db.add_all([q, a])
        db.flush()
        db.add(Feedback(message_id=a.id, user_id=user_id, rating=1))
        db.commit()


def _left(*ids: str) -> set[str]:
    with database.SessionLocal() as db:
        convs = set(db.scalars(select(Conversation.id).where(Conversation.id.in_(ids))))
        msgs = set(db.scalars(select(Message.conversation_id).where(Message.conversation_id.in_(ids))))
        assert msgs <= convs  # no orphaned messages
        return convs


def test_clear_deletes_only_that_customers_threads_with_messages_and_feedback(client):
    _thread("t-mine-1", 601)
    _thread("t-mine-2", 601)
    _thread("t-other", 602)
    r = client.post("/internal/conversations/purge", json={"user_id": 601}, headers=internal_header())
    assert r.status_code == 200 and r.json() == {"deleted": 2}
    assert _left("t-mine-1", "t-mine-2", "t-other") == {"t-other"}
    with database.SessionLocal() as db:
        assert db.scalar(select(Feedback).where(Feedback.user_id == 601)) is None
        assert db.scalar(select(Feedback).where(Feedback.user_id == 602)) is not None


def test_ids_are_only_deleted_for_their_owner_when_a_user_is_given(client):
    _thread("t-a", 611)
    _thread("t-b", 612)
    body = {"user_id": 611, "conversation_ids": ["t-a", "t-b"]}
    assert client.post("/internal/conversations/purge", json=body, headers=internal_header()).json()["deleted"] == 1
    assert _left("t-a", "t-b") == {"t-b"}


def test_purge_is_internal_only_and_needs_a_target(client):
    assert client.post("/internal/conversations/purge", json={"user_id": 1}).status_code in (401, 403)
    r = client.post("/internal/conversations/purge", json={"user_id": 1}, headers=auth_header(1))
    assert r.status_code in (401, 403)
    assert client.post("/internal/conversations/purge", json={}, headers=internal_header()).status_code == 422


def test_retention_deletes_threads_whose_last_message_is_too_old(client, monkeypatch):
    monkeypatch.setenv("SUPPORT_MEMORY_DAYS", "90")
    _thread("t-old", 621, age_days=91)
    _thread("t-new", 621, age_days=89)
    with database.SessionLocal() as db:
        assert threads.purge_expired(db) >= 1
    assert _left("t-old", "t-new") == {"t-new"}


def test_follow_up_history_ignores_messages_past_retention(client, monkeypatch):
    from app.assistant import _history

    monkeypatch.setenv("SUPPORT_MEMORY_DAYS", "30")
    _thread("t-hist", 631, age_days=31)
    with database.SessionLocal() as db:
        assert _history(db, "t-hist") == []
    monkeypatch.setenv("SUPPORT_MEMORY_DAYS", "90")
    with database.SessionLocal() as db:
        assert len(_history(db, "t-hist")) == 2
