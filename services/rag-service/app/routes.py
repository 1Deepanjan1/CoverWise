import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_ai import settings as ai_settings
from coverwise_ai.embeddings import EmbeddingMismatch, get_embedding_model
from coverwise_ai.guardrails import looks_like_injection
from coverwise_ai.usage import BudgetExceeded
from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_internal

from . import assistant, retrieval, store, threads
from .database import database
from .models import Chunk, Conversation, Feedback, Message
from .schemas import ChatRequest, ChatResponse, FeedbackRequest, IndexRequest, PurgeRequest, SearchRequest

logger = logging.getLogger("rag")
router = APIRouter(prefix="/assistant", tags=["assistant"])
internal = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(require_internal)])


@router.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    threads.cleanup_if_due(database.SessionLocal)  # retention of old threads (at most once a day)
    try:  # query embedding and follow-up rewriting also count against the daily AI budget
        prep = assistant.prepare(db, user, body.message, body.conversation_id, body.category, body.plan_id)
    except BudgetExceeded as exc:
        raise assistant.budget_error() from exc
    if body.stream:
        return StreamingResponse(
            assistant.stream_answer(prep, user),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},  # tell Nginx not to buffer
        )
    return assistant.answer(prep, user)


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise ApiError(404, "Conversation not found")
    messages = db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id)).all()
    return {
        "id": conv.id,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "citations": m.citations,
                "refused": m.refused,
                "created_at": m.created_at,
            }
            for m in messages
        ],
    }


@router.post("/feedback", status_code=201)
def feedback(
    body: FeedbackRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    msg = db.get(Message, body.message_id)
    conv = db.get(Conversation, msg.conversation_id) if msg else None
    if msg is None or msg.role != "assistant" or conv is None or conv.user_id != user.id:
        raise ApiError(404, "Message not found")
    existing = db.scalar(select(Feedback).where(Feedback.message_id == msg.id, Feedback.user_id == user.id))
    if existing:
        existing.rating, existing.comment = body.rating, body.comment
    else:
        db.add(Feedback(message_id=msg.id, user_id=user.id, rating=body.rating, comment=body.comment))
    db.commit()
    return {"message_id": msg.id, "rating": body.rating}


# ---- internal: document-service indexing and (Phase 2) agent search ----


@internal.post("/chunks")
def index_chunks(body: IndexRequest, db: Session = Depends(database.session)):
    texts = [f"{body.title} › {c.section}\n{c.content}" for c in body.chunks]
    space = ai_settings.embedding_space()  # read before embedding: the vectors are labelled with this space
    try:
        vectors = get_embedding_model().embed(texts)
    except EmbeddingMismatch as exc:
        logger.error("embedding_mismatch", extra={"space": space})
        raise ApiError(502, "Embedding size does not match the configured model", "EMBEDDING_MISMATCH") from exc
    except BudgetExceeded as exc:
        raise ApiError(
            429, "Daily AI usage limit reached; indexing paused until tomorrow", "AI_BUDGET_EXCEEDED"
        ) from exc
    except Exception as exc:  # noqa: BLE001
        logger.error("embedding_error", extra={"error_type": type(exc).__name__})
        raise ApiError(502, "Embedding service failed", "UPSTREAM_ERROR") from exc
    rows = []
    flagged = 0
    for c, vec in zip(body.chunks, vectors, strict=True):
        is_flagged = looks_like_injection(c.content)  # possible instructions hidden in the document
        flagged += is_flagged
        rows.append(
            Chunk(
                document_id=body.document_id,
                version=body.version,
                ordinal=c.ordinal,
                title=body.title,
                doc_type=body.doc_type,
                category=body.category,
                plan_id=body.plan_id,
                provider=body.provider,
                visibility=body.visibility,
                section=c.section,
                section_type=c.section_type,
                page_from=c.page_from,
                page_to=c.page_to,
                content=c.content,
                embedding=vec,
                embedding_space=space,
                flagged=is_flagged,
            )
        )
    store.replace_document(db, rows)
    logger.info(
        "document_chunks_indexed",
        extra={"document_id": body.document_id, "version": body.version, "chunks": len(rows), "flagged": flagged},
    )
    return {"indexed": len(rows), "flagged": flagged}


@internal.get("/index/status")
def index_status(db: Session = Depends(database.session)):
    """Embedding spaces in the index (P6 reindex check). Counts only; no content."""
    return store.index_status(db)


@internal.post("/documents/{document_id}/deactivate")
def deactivate(document_id: int, db: Session = Depends(database.session)):
    return {"removed": store.deactivate_document(db, document_id)}


@internal.post("/conversations/purge")
def purge_conversations(body: PurgeRequest, db: Session = Depends(database.session)):
    """P7 "Clear chat history" and retention (called by agent-service): deletes threads, messages and feedback."""
    return {"deleted": threads.purge(db, body.user_id, body.conversation_ids)}


@internal.post("/search")
def search(body: SearchRequest, db: Session = Depends(database.session)):
    hits = retrieval.search(db, body.query, body.role, body.category, body.plan_id, body.top_n)
    return [
        {
            "chunk_id": h.chunk.id,
            "document_id": h.chunk.document_id,
            "title": h.chunk.title,
            "section": h.chunk.section,
            "section_type": h.chunk.section_type,
            "page_from": h.chunk.page_from,
            "page_to": h.chunk.page_to,
            "score": round(h.score, 5),
            "similarity": round(h.similarity, 4),
            "content": h.chunk.content,
        }
        for h in hits
    ]
