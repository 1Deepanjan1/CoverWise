"""Support escalations and conversation memory (agent-service's own tables; no other service is written to)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import memory
from .database import database
from .models import SupportConversation, SupportEscalation

RECENT_TURNS = 6
SUMMARY_CHARS = 1200


def out(e: SupportEscalation) -> dict:
    return {"id": e.id, "reference": e.reference, "status": e.status}


def admin_out(e: SupportEscalation) -> dict:
    return {
        **out(e),
        "conversation_id": e.conversation_id,
        "user_id": e.user_id,
        "reason": e.reason,
        "topics": e.topics or [],
        "summary": e.summary,
        "resolution_note": e.resolution_note,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "resolved_at": e.resolved_at.isoformat() if e.resolved_at else None,
    }


def create(state: dict, reason: str) -> dict:
    """Open an escalation for this conversation, or return the one already open (no duplicates per conversation)."""
    conversation = state.get("conversation") or {}
    actor = state.get("actor") or {}
    intents = [i for i in (state.get("support") or {}).get("intents") or [] if i != "human"]
    recent = list(conversation.get("recent") or [])
    if state.get("message") and (not recent or recent[-1] != state["message"]):
        recent.append(state["message"])  # already PII-masked by the route
    summary = "\n".join(f"- {m}" for m in recent[-RECENT_TURNS:])[:SUMMARY_CHARS] or "(no message)"
    with database.SessionLocal() as db:
        existing = None
        if conversation.get("id"):
            existing = db.scalar(
                select(SupportEscalation).where(
                    SupportEscalation.conversation_id == conversation["id"],
                    SupportEscalation.user_id == actor.get("user_id"),
                    SupportEscalation.status == "OPEN",
                )
            )
        if existing is not None:
            existing.topics = sorted(set(existing.topics or []) | set(intents))
            existing.summary = summary
            db.commit()
            return out(existing)
        row = SupportEscalation(
            conversation_id=conversation.get("id"),
            run_id=state.get("run_id"),
            user_id=actor.get("user_id"),
            reason=reason,
            topics=sorted(set(intents)),
            summary=summary,
        )
        db.add(row)
        db.commit()
        return out(row)


def conversation_for(db: Session, user_id: int, conversation_id: str | None, scope: dict) -> SupportConversation:
    """The customer's own conversation, or a new one. Someone else's id is treated as unknown (404 at the route)."""
    if conversation_id:
        conv = memory.active_conversation(db, user_id, conversation_id)  # own and within retention, else unknown
        if conv is None:
            return None
        if scope:
            conv.scope = scope
        return conv
    conv = SupportConversation(id=uuid.uuid4().hex, user_id=user_id, scope=scope or None, recent=[])
    db.add(conv)
    db.commit()
    return conv


def context(conv: SupportConversation, escalate: bool, previous: dict | None = None) -> dict:
    """What the graph sees of the conversation (plain JSON in the checkpoint; no tokens, no records). `topic`, `refs`
    and `previous` are identifiers only (P7 memory): the records themselves are always fetched again."""
    return {
        "id": conv.id,
        "pending": conv.pending,
        "unresolved": conv.unresolved or 0,
        "scope": conv.scope or {},
        "rag_conversation_id": conv.rag_conversation_id,
        "recent": list(conv.recent or [])[-RECENT_TURNS:],
        "escalate": escalate,
        "turns": conv.turns or 0,
        "topic": conv.topic or [],
        "refs": conv.refs or {},
        "previous": previous,
    }


def remember(db: Session, conv: SupportConversation, message: str, reply: dict, values: dict, rag_id) -> None:
    """After a turn: keep the pending question (if we asked one), the unanswered count, the assistant's thread and
    the memory (topic and episode summary)."""
    support = values.get("support") or {}
    resolution = support.get("resolution") or {}
    conv.pending = resolution.get("clarification") if resolution.get("next") == "clarify" else None
    if support.get("escalation"):
        conv.unresolved = 0
    elif reply.get("answered") or resolution.get("next") == "clarify":
        conv.unresolved = 0
    else:
        conv.unresolved = (conv.unresolved or 0) + 1
    if rag_id:
        conv.rag_conversation_id = rag_id
    conv.recent = (list(conv.recent or []) + [message])[-RECENT_TURNS:]
    conv.turns = (conv.turns or 0) + 1
    memory.record(conv, values, reply)
    conv.updated_at = datetime.now(UTC)
    db.commit()
