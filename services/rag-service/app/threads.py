"""Assistant conversation threads: deletion for "Clear chat history" and the retention cleanup (P7).

Threads hold masked questions and answers. They are deleted with their feedback when the customer clears their chat
history (agent-service calls the internal route with the customer's id) or when their last message is older than
SUPPORT_MEMORY_DAYS (90 by default, shared with agent-service), checked at startup and at most once a day.
"""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from coverwise_common import config

from .models import Conversation, Feedback, Message

logger = logging.getLogger("rag.threads")
CLEANUP_INTERVAL = 24 * 3600
_lock = threading.Lock()
_last_cleanup = 0.0


def memory_days() -> int:
    try:
        return max(1, min(3650, int(config.env("SUPPORT_MEMORY_DAYS", "90") or "90")))
    except ValueError:
        return 90


def cutoff() -> datetime:
    return datetime.now(UTC) - timedelta(days=memory_days())


def _delete(db: Session, ids: list[str]) -> int:
    if not ids:
        return 0
    message_ids = select(Message.id).where(Message.conversation_id.in_(ids))
    db.execute(delete(Feedback).where(Feedback.message_id.in_(message_ids)))
    db.execute(delete(Message).where(Message.conversation_id.in_(ids)))
    deleted = db.execute(delete(Conversation).where(Conversation.id.in_(ids))).rowcount
    db.commit()
    return deleted


def purge(db: Session, user_id: int | None = None, conversation_ids: list[str] | None = None) -> int:
    """Delete one customer's threads (all of them, or the given ids that are theirs), or the given ids."""
    q = select(Conversation.id)
    if user_id is not None:
        q = q.where(Conversation.user_id == user_id)
    if conversation_ids is not None:
        q = q.where(Conversation.id.in_(conversation_ids))
    return _delete(db, list(db.scalars(q)))


def purge_expired(db: Session) -> int:
    """Threads whose last message (or creation, if empty) is older than the retention period."""
    limit = cutoff()
    last = (
        select(Conversation.id)
        .outerjoin(Message, Message.conversation_id == Conversation.id)
        .group_by(Conversation.id, Conversation.created_at)
        .having(func.coalesce(func.max(Message.created_at), Conversation.created_at) < limit)
    )
    deleted = _delete(db, list(db.scalars(last)))
    if deleted:
        logger.info("assistant_threads_expired", extra={"deleted": deleted})
    return deleted


def cleanup_if_due(db_factory, force: bool = False) -> int | None:
    global _last_cleanup
    with _lock:
        if not force and _last_cleanup and time.monotonic() - _last_cleanup < CLEANUP_INTERVAL:
            return None
        _last_cleanup = time.monotonic()
    try:
        with db_factory() as db:
            return purge_expired(db)
    except Exception as exc:  # noqa: BLE001 - cleanup must never take the assistant down
        logger.warning("assistant_thread_cleanup_failed", extra={"error": type(exc).__name__})
        return None
