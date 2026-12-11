"""Ask CoverWise memory (P7), in agent-service's own tables. No new store, no embeddings of customer chats.

* Short-term: each conversation keeps its last masked messages, the pending clarifying question and the topic of
  the last turn (intents and claim/policy numbers, never statuses), so "and when was it submitted?" works.
* Episodic: a short summary per conversation (topics, numbers, outcome) and the customer's support requests. A new
  chat sees the last conversation's numbers only, and the customer can ask what happened to their request.
* Semantic: the existing RAG knowledge base (rag-service); nothing here.

Every query is filtered by the signed-in customer's id. Memory older than SUPPORT_MEMORY_DAYS (90) is never
retrieved and is deleted by the cleanup (at startup and at most once a day). "Clear chat history" deletes the
customer's conversations, their run checkpoints and their assistant threads in rag-service; open support requests
and the audit trail (with chat text removed) are kept for the support team.
"""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from coverwise_common.db import Database

from . import settings
from .database import database
from .models import MEMORY_COLUMNS, AgentRun, AgentStep, SupportConversation, SupportEscalation
from .state import CaseKind

logger = logging.getLogger("agent.memory")

RECENT_EPISODES = 5  # earlier conversations a customer (or the history tool) sees
MAX_REFS = 5  # numbers remembered per intent and conversation
REF_INTENTS = ("claim_status", "policy_status", "payment_status", "policy_question")
CLEANUP_INTERVAL = 24 * 3600
_cleanup_lock = threading.Lock()
_last_cleanup = 0.0


def cutoff() -> datetime:
    return datetime.now(UTC) - timedelta(days=settings.support_memory_days())


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes (stored as UTC); PostgreSQL returns aware ones."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _iso(value: datetime | None) -> str | None:
    value = _aware(value)
    return value.isoformat() if value else None


# ---------------------------------------------------------------- migration (existing databases keep their rows)
def migrate(db: Database) -> list[str]:
    """Add the P7 columns to an existing support_conversations table. Idempotent; never drops or rewrites rows.
    Returns the columns added (empty when the table was created with them or migrated before)."""
    postgres = db.engine.dialect.name == "postgresql"
    added = []
    with db.engine.begin() as conn:
        if postgres:
            existing = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'support_conversations'"
                    )
                )
            }
        else:
            existing = {r[1] for r in conn.execute(text("PRAGMA table_info(support_conversations)"))}
        for name, kind in MEMORY_COLUMNS.items():
            if name in existing:
                continue
            conn.execute(text(f"ALTER TABLE support_conversations ADD COLUMN {name} {kind}"))
            added.append(name)
    if added:
        logger.info("memory_migrated", extra={"columns": added})
    return added


# ---------------------------------------------------------------- what a turn leaves behind (identifiers only)
def _evidence(values: dict, source: str):
    for item in (values.get("evidence") or {}).values():
        if item.get("source") == source:
            return item.get("data")
    return None


def turn_topic(values: dict) -> list[dict]:
    """The topic of this turn: status intents with the claim/policy numbers they were about. Empty when the turn
    was not about a record (greeting, refusal, escalation only), so the previous topic is kept."""
    from . import support  # avoid an import cycle (support imports state only)

    sup = values.get("support") or {}
    intents = [i for i in sup.get("intents") or [] if i in support.STATUS_INTENTS or i == "policy_question"]
    topic = []
    for intent in intents:
        refs: list[str] = []
        if intent == "claim_status":
            claim = _evidence(values, "my_claim")
            if isinstance(claim, dict) and claim.get("claim_number"):
                refs = [claim["claim_number"]]
            else:
                chosen = support.chosen_claim(values)
                refs = [chosen["claim_number"]] if chosen and chosen.get("claim_number") else []
        elif intent == "policy_status":
            policy = _evidence(values, "my_policy")
            if isinstance(policy, dict) and policy.get("policy_number"):
                refs = [policy["policy_number"]]
            else:
                refs = list(sup.get("policy_numbers") or [])[:1]
        elif intent == "payment_status":
            refs = list(sup.get("policy_numbers") or [])[:1]
        elif intent == "policy_question":
            choice = support.policy_choice(values)
            if not (choice and choice.get("state") == "one"):
                continue  # a general question about plans is not about one of the customer's records
            refs = [choice["policy"].get("policy_number")] if choice["policy"].get("policy_number") else []
        topic.append({"intent": intent, "refs": [r for r in refs if r]})
    return topic


def outcome(reply: dict, sup: dict) -> str:
    if sup.get("escalation"):
        return "escalated"
    if ((sup.get("resolution") or {}).get("next")) == "clarify":
        return "clarified"
    return "answered" if reply.get("answered") else "unanswered"


def record(conv: SupportConversation, values: dict, reply: dict) -> None:
    """Update the conversation's short-term topic and its episode summary (caller commits)."""
    sup = values.get("support") or {}
    topic = turn_topic(values)
    substantive = {"claim_status", "policy_status", "payment_status", "kyc_status", "policy_question"}
    if topic or substantive & set(sup.get("intents") or []):
        conv.topic = topic  # a new subject replaces the old one; greetings and escalations keep it
    seen = [i for i in sup.get("intents") or [] if i != "greeting"]
    conv.topics = sorted(set(conv.topics or []) | set(seen))
    refs = {k: list(v) for k, v in (conv.refs or {}).items()}
    for t in topic:
        if t["intent"] in REF_INTENTS and t["refs"]:
            merged = list(dict.fromkeys([*t["refs"], *refs.get(t["intent"], [])]))
            refs[t["intent"]] = merged[:MAX_REFS]
    if refs:  # never assign None: SQLAlchemy would store JSON null
        conv.refs = refs
    conv.outcome = outcome(reply, sup)


# ---------------------------------------------------------------- retrieval (always the customer's own, in retention)
def _live(q):
    return q.where(SupportConversation.updated_at >= cutoff())


def active_conversation(db: Session, user_id: int, conversation_id: str) -> SupportConversation | None:
    """The customer's own conversation if it is still within retention; otherwise None (404 at the route)."""
    conv = db.get(SupportConversation, conversation_id)
    if conv is None or conv.user_id != user_id or _aware(conv.updated_at) < cutoff():
        return None
    return conv


def previous(db: Session, user_id: int, exclude: str | None) -> dict | None:
    """The numbers the customer's most recent earlier conversation was about (no text, no statuses)."""
    q = _live(select(SupportConversation).where(SupportConversation.user_id == user_id))
    if exclude:
        q = q.where(SupportConversation.id != exclude)
    for conv in db.scalars(q.order_by(SupportConversation.updated_at.desc()).limit(RECENT_EPISODES)):
        if conv.refs:
            return {"refs": conv.refs, "at": _iso(conv.updated_at)}
    return None


def history(db: Session, user_id: int) -> dict:
    """The customer's recent conversations (summaries) and support requests. Staff notes are never included."""
    q = _live(select(SupportConversation).where(SupportConversation.user_id == user_id))
    conversations = db.scalars(q.order_by(SupportConversation.updated_at.desc()).limit(RECENT_EPISODES)).all()
    requests = db.scalars(
        select(SupportEscalation)
        .where(
            SupportEscalation.user_id == user_id,
            or_(SupportEscalation.status == "OPEN", SupportEscalation.resolved_at >= cutoff()),
        )
        .order_by(SupportEscalation.created_at.desc())
        .limit(RECENT_EPISODES)
    ).all()
    return {
        "retention_days": settings.support_memory_days(),
        "conversations": [
            {
                "id": c.id,
                "started_at": _iso(c.created_at),
                "last_active_at": _iso(c.updated_at),
                "turns": c.turns or 0,
                "topics": c.topics or [],
                "refs": c.refs or {},
                "outcome": c.outcome,
            }
            for c in conversations
        ],
        "escalations": [
            {
                "reference": e.reference,
                "status": e.status,
                "topics": e.topics or [],
                "created_at": _iso(e.created_at),
                "resolved_at": _iso(e.resolved_at),
            }
            for e in requests
        ],
    }


# ---------------------------------------------------------------- deletion: checkpoints, assistant threads, cleanup
def _delete_checkpoints(run_ids: list[str]) -> int:
    from .checkpoint import get_checkpointer

    saver = get_checkpointer()
    deleted = 0
    for run_id in run_ids:
        try:
            saver.delete_thread(run_id)
            deleted += 1
        except Exception as exc:  # noqa: BLE001 - one failed thread must not stop the rest
            logger.warning("checkpoint_delete_failed", extra={"run_id": run_id, "error": type(exc).__name__})
    return deleted


def _redact_steps(db: Session, run_ids: list[str]) -> None:
    """Keep the audit trail (nodes, tools, codes) but drop chat text: the policy question argument."""
    for step in db.scalars(select(AgentStep).where(AgentStep.run_id.in_(run_ids))):
        planned = (step.detail or {}).get("planned")
        if planned and any("question" in (c.get("args") or {}) for c in planned):
            cleaned = [{**c, "args": {**c["args"], "question": "[cleared]"}} if "question" in (c.get("args") or {})
                       else c for c in planned]  # fmt: skip
            step.detail = {**step.detail, "planned": cleaned}


def _purge_rag(payload: dict) -> int:
    """Delete assistant threads in rag-service (internal, owner-checked by user id there)."""
    from . import tools

    done = tools.transport("POST", "rag", "/internal/conversations/purge", json=payload, timeout=10)
    return int((done or {}).get("deleted") or 0)


def _support_runs(db: Session, user_id: int | None = None, before: datetime | None = None) -> list[AgentRun]:
    q = select(AgentRun).where(AgentRun.kind == CaseKind.CUSTOMER_MESSAGE)
    if user_id is not None:
        q = q.where(AgentRun.started_by == user_id)
    if before is not None:
        q = q.where(AgentRun.created_at < before)
    return [r for r in db.scalars(q) if not (r.summary or {}).get("memory_cleared")]


def _forget_runs(db: Session, runs: list[AgentRun]) -> int:
    ids = [r.id for r in runs]
    if not ids:
        return 0
    deleted = _delete_checkpoints(ids)
    _redact_steps(db, ids)
    for r in runs:
        r.summary = {**(r.summary or {}), "memory_cleared": True}
    return deleted


def clear(db: Session, user_id: int) -> dict:
    """Clear chat history for one customer. Assistant threads first: if rag-service can't be reached nothing is
    deleted and the customer is told to try again (no half-cleared history)."""
    rag = _purge_rag({"user_id": user_id})
    conversations = db.execute(delete(SupportConversation).where(SupportConversation.user_id == user_id)).rowcount
    checkpoints = _forget_runs(db, _support_runs(db, user_id=user_id))
    db.commit()
    open_requests = db.scalars(
        select(SupportEscalation).where(SupportEscalation.user_id == user_id, SupportEscalation.status == "OPEN")
    ).all()
    logger.info("memory_cleared", extra={"user_id": user_id, "conversations": conversations,
                                         "checkpoints": checkpoints, "rag_threads": rag})  # fmt: skip
    return {
        "conversations": conversations,
        "checkpoints": checkpoints,
        "assistant_threads": rag,
        "kept_open_requests": [e.reference for e in open_requests],
    }


def purge_expired() -> dict:
    """Retention cleanup for every customer: conversations, run checkpoints, assistant threads and resolved support
    requests older than SUPPORT_MEMORY_DAYS. Open requests are kept until the team resolves them."""
    limit = cutoff()
    with database.SessionLocal() as db:
        expired = db.scalars(select(SupportConversation).where(SupportConversation.updated_at < limit)).all()
        rag_ids = [c.rag_conversation_id for c in expired if c.rag_conversation_id]
        rag = 0
        if rag_ids:
            try:
                rag = _purge_rag({"conversation_ids": rag_ids})
            except Exception as exc:  # noqa: BLE001 - rag-service purges its own old threads at startup too
                logger.warning("rag_purge_failed", extra={"error": type(exc).__name__})
        conversations = len(expired)
        if expired:
            db.execute(delete(SupportConversation).where(SupportConversation.id.in_([c.id for c in expired])))
        checkpoints = _forget_runs(db, _support_runs(db, before=limit))
        requests = db.execute(
            delete(SupportEscalation).where(
                SupportEscalation.status == "RESOLVED", SupportEscalation.resolved_at < limit
            )
        ).rowcount
        db.commit()
    result = {"conversations": conversations, "checkpoints": checkpoints, "assistant_threads": rag,
              "resolved_requests": requests}  # fmt: skip
    if any(result.values()):
        logger.info("memory_retention_cleanup", extra=result)
    return result


def cleanup_if_due(force: bool = False) -> dict | None:
    """Run the retention cleanup at most once per CLEANUP_INTERVAL (called at startup and on chat requests)."""
    global _last_cleanup
    with _cleanup_lock:
        if not force and time.monotonic() - _last_cleanup < CLEANUP_INTERVAL and _last_cleanup:
            return None
        _last_cleanup = time.monotonic()
    try:
        return purge_expired()
    except Exception as exc:  # noqa: BLE001 - cleanup must never take the chat down
        logger.warning("memory_cleanup_failed", extra={"error": type(exc).__name__})
        return None


def reset_for_tests() -> None:
    global _last_cleanup
    _last_cleanup = 0.0
