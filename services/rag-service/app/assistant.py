"""AI Policy Assistant: guard → conversation → (condense) → cache → retrieve → generate → validate → store."""

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_ai import settings as ai_settings
from coverwise_ai.cache import TTLCache
from coverwise_ai.chat import get_chat_model
from coverwise_ai.grounding import ground_answer, settled_sentences, split_sentences
from coverwise_ai.guardrails import (
    check_model_output,
    check_user_input,
    classify_scope,
    mask_pii,
    scan_retrieved_text,
    validate_citations,
)
from coverwise_ai.prompts import (
    NO_ANSWER,
    OUT_OF_SCOPE_TEXT,
    REFUSAL_TEXT,
    SCOPE_TEXTS,
    ContextChunk,
    build_condense_messages,
    build_rag_messages,
)
from coverwise_ai.usage import BudgetExceeded
from coverwise_common import config
from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser

from . import retrieval, store, threads
from .database import database
from .models import Conversation, Message

logger = logging.getLogger("rag.assistant")

# Answers are cached per (index version, role scope, filters, question). Never cached when the question
# contained personal data or depends on earlier turns, so one customer's details can't reach another.
answer_cache = TTLCache(maxsize=1000, ttl_seconds=24 * 3600)
UNAVAILABLE_TEXT = "The assistant is temporarily unavailable. Please try again in a moment."
BUDGET_TEXT = "The assistant has reached today's usage limit. Please try again tomorrow."


def budget_error() -> ApiError:
    """429 returned when the daily AI token cap (AI_DAILY_TOKEN_LIMIT) would be exceeded."""
    return ApiError(429, BUDGET_TEXT, "AI_BUDGET_EXCEEDED")


@dataclass
class Prepared:
    conversation_id: str
    question: str
    pii: bool
    messages: list[dict] = field(default_factory=list)
    chunks: list[ContextChunk] = field(default_factory=list)
    doc_ids: dict[int, int] = field(default_factory=dict)  # citation number → document id
    plan_ids: dict[int, int | None] = field(default_factory=dict)  # citation number → plan (None = general document)
    cache_key: str | None = None
    final: dict | None = None  # set when no model call is needed (refusal or cache hit)
    timings: dict = field(default_factory=dict)


def _conversation(db: Session, user: CurrentUser, conversation_id: str | None) -> Conversation:
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
        if conv is None or conv.user_id != user.id:
            raise ApiError(404, "Conversation not found")
        return conv
    conv = Conversation(id=str(uuid.uuid4()), user_id=user.id)
    db.add(conv)
    db.commit()
    return conv


def _history(db: Session, conversation_id: str) -> list[dict]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.created_at >= threads.cutoff())  # retention
        .order_by(Message.id.desc())
        .limit(6)
    ).all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows) if not m.refused]


def prepare(
    db: Session, user: CurrentUser, message: str, conversation_id: str | None, category: str | None, plan_id: int | None
) -> Prepared:
    t0 = time.perf_counter()
    masked, pii = mask_pii(message)
    conv = _conversation(db, user, conversation_id)
    prep = Prepared(conversation_id=conv.id, question=masked, pii=pii)

    guard = check_user_input(message)
    if not guard.allowed:
        logger.warning("assistant_input_blocked", extra={"reason": guard.reason, "user_id": user.id})
        prep.final = {"answer": OUT_OF_SCOPE_TEXT, "citations": [], "refused": True, "reason": guard.reason}
        return prep
    scope = classify_scope(message)
    if scope:  # account data, claim decisions or advice: the documents can't answer these safely
        prep.final = {"answer": SCOPE_TEXTS[scope], "citations": [], "refused": True, "reason": scope}
        return prep

    history = _history(db, conv.id)
    question = masked
    if history:
        question = get_chat_model().complete(build_condense_messages(masked, history), max_tokens=120) or masked
        if not check_user_input(question).allowed:
            question = masked
    prep.question = question

    if not history and not pii:
        scope = "admin" if user.is_admin else "customer"
        # the provider and embedding space are part of the key, so a fake-model answer is never served after a switch
        space = f"{ai_settings.provider()}|{ai_settings.embedding_space()}"
        raw = f"{store.index_version(db)}|{space}|{scope}|{category}|{plan_id}|{' '.join(question.lower().split())}"
        prep.cache_key = hashlib.sha256(raw.encode()).hexdigest()
        cached = answer_cache.get(prep.cache_key)
        if cached:
            prep.final = {**cached, "cached": True}
            return prep

    t1 = time.perf_counter()
    hits = retrieval.search(db, question, "admin" if user.is_admin else "customer", category, plan_id)
    prep.timings["retrieve_ms"] = round((time.perf_counter() - t1) * 1000, 1)
    safe = [h for h in hits if not scan_retrieved_text(h.chunk.content)]
    if len(safe) < len(hits):  # indirect prompt injection planted in a document: never show it to the model
        logger.warning("assistant_chunks_dropped", extra={"reason": "injection", "count": len(hits) - len(safe)})
    hits = safe
    if not hits:
        prep.final = {"answer": REFUSAL_TEXT, "citations": [], "refused": True, "reason": "no_relevant_documents"}
        return prep

    prep.chunks = [
        ContextChunk(i + 1, h.chunk.title, h.chunk.section, h.chunk.page_from, h.chunk.page_to, h.chunk.content)
        for i, h in enumerate(hits)
    ]
    prep.doc_ids = {i + 1: h.chunk.document_id for i, h in enumerate(hits)}
    prep.plan_ids = {i + 1: h.chunk.plan_id for i, h in enumerate(hits)}
    prep.messages = build_rag_messages(question, prep.chunks, history)
    prep.timings["prepare_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return prep


def grounding_enabled() -> bool:
    return (config.env("RAG_GROUNDING", "true") or "true").lower() != "false"


def _refusal(reason: str, text: str = REFUSAL_TEXT) -> dict:
    return {"answer": text, "citations": [], "refused": True, "reason": reason, "grounding": None}


def finalize(prep: Prepared, raw_answer: str) -> dict:
    """Validate the model's answer: no leaked instructions, valid citations, every sentence grounded."""
    raw = raw_answer.strip()
    if raw == NO_ANSWER:
        return _refusal("no_answer")
    if not check_model_output(raw).allowed:
        logger.warning("assistant_output_blocked", extra={"reason": "prompt_leak"})
        return _refusal("prompt_leak", OUT_OF_SCOPE_TEXT)
    answer, used = validate_citations(raw, len(prep.chunks))
    if not used:
        return _refusal("no_citations")
    grounding = None
    if grounding_enabled():
        report = ground_answer(answer, {c.n: c.content for c in prep.chunks})
        if not report.supported:
            logger.info("assistant_ungrounded", extra={"reasons": report.reasons})
            return _refusal("ungrounded")
        if report.dropped:
            logger.info("assistant_sentences_dropped", extra={"count": report.dropped, "reasons": report.reasons})
        answer, used = validate_citations(report.answer, len(prep.chunks))
        grounding = report.as_dict()
    answer, _ = mask_pii(answer)  # defence in depth: never echo identifiers
    by_n = {c.n: c for c in prep.chunks}
    citations = [
        {
            "n": n,
            "document_id": prep.doc_ids[n],
            "title": by_n[n].title,
            "section": by_n[n].section,
            "page_from": by_n[n].page_from,
            "page_to": by_n[n].page_to,
            "plan_id": prep.plan_ids.get(n),
        }
        for n in used
    ]
    return {"answer": answer, "citations": citations, "refused": False, "reason": None, "grounding": grounding}


def save(prep: Prepared, result: dict, user: CurrentUser) -> dict:
    """Store both turns (masked) and the cache entry; returns the API payload."""
    with database.SessionLocal() as db:
        db.add(
            Message(conversation_id=prep.conversation_id, role="user", content=prep.question, refused=result["refused"])
        )
        reply = Message(
            conversation_id=prep.conversation_id,
            role="assistant",
            content=result["answer"],
            citations=result["citations"],
            refused=result["refused"],
        )
        db.add(reply)
        db.commit()
        message_id = reply.id
    if prep.cache_key and not result["refused"] and not result.get("cached"):
        answer_cache.set(
            prep.cache_key, {k: result.get(k) for k in ("answer", "citations", "refused", "reason", "grounding")}
        )
    logger.info(
        "assistant_answer",
        extra={
            "user_id": user.id,
            "refused": result["refused"],
            "reason": result.get("reason"),
            "cached": bool(result.get("cached")),
            "chunks": len(prep.chunks),
            **prep.timings,
        },
    )
    return {
        "conversation_id": prep.conversation_id,
        "message_id": message_id,
        "answer": result["answer"],
        "citations": result["citations"],
        "refused": result["refused"],
        "reason": result.get("reason"),
        "cached": bool(result.get("cached")),
        "pii_masked": prep.pii,
        "grounding": result.get("grounding"),
    }


def answer(prep: Prepared, user: CurrentUser) -> dict:
    if prep.final is None:
        t = time.perf_counter()
        try:
            raw = get_chat_model().complete(prep.messages)
        except BudgetExceeded as exc:
            raise budget_error() from exc
        except Exception as exc:  # noqa: BLE001 - provider errors must not leak details
            logger.error("model_error", extra={"error_type": type(exc).__name__})
            raise ApiError(503, UNAVAILABLE_TEXT, "MODEL_UNAVAILABLE") from exc
        prep.timings["generate_ms"] = round((time.perf_counter() - t) * 1000, 1)
        return save(prep, finalize(prep, raw), user)
    return save(prep, prep.final, user)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _clean_sentence(prep: Prepared, sentence: str) -> str:
    text, _ = validate_citations(sentence, len(prep.chunks))
    return mask_pii(text)[0]


def stream_answer(prep: Prepared, user: CurrentUser) -> Iterator[str]:
    """Server-sent events: `meta`, then `token`s, then `done` with the validated answer and citations.

    Only validated text is streamed: the model's output is buffered and released sentence by sentence once a
    sentence has passed the prompt-leak, citation and grounding checks. Raw model text never reaches the
    client. Clients still replace the streamed text with `done.answer`.
    """
    yield _sse("meta", {"conversation_id": prep.conversation_id})
    if prep.final is not None:
        yield _sse("done", save(prep, prep.final, user))
        return
    parts: list[str] = []
    emitted = 0
    chunks = {c.n: c.content for c in prep.chunks}
    t = time.perf_counter()
    try:
        for token in get_chat_model().stream(prep.messages):
            parts.append(token)
            text = "".join(parts)
            if not check_model_output(text).allowed:
                break  # leaking instructions: stop reading; finalize() turns this into a refusal
            complete = split_sentences(text)[:-1]  # the last sentence may still be growing
            if not complete:
                continue
            joined = " ".join(complete)
            kept = settled_sentences(joined, chunks) if grounding_enabled() else complete
            for sentence in kept[emitted:]:
                yield _sse("token", {"text": (" " if emitted else "") + _clean_sentence(prep, sentence)})
                emitted += 1
    except BudgetExceeded:
        yield _sse("error", {"code": "AI_BUDGET_EXCEEDED", "message": BUDGET_TEXT})
        return
    except Exception as exc:  # noqa: BLE001
        logger.error("model_error", extra={"error_type": type(exc).__name__})
        yield _sse("error", {"code": "MODEL_UNAVAILABLE", "message": UNAVAILABLE_TEXT})
        return
    prep.timings["generate_ms"] = round((time.perf_counter() - t) * 1000, 1)
    result = finalize(prep, "".join(parts))
    if not result["refused"]:
        for sentence in split_sentences(result["answer"])[emitted:]:
            yield _sse("token", {"text": (" " if emitted else "") + sentence})
            emitted += 1
    yield _sse("done", save(prep, result, user))
