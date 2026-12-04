"""Hybrid retrieval: vector + keyword search, Reciprocal Rank Fusion, relevance gate."""

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from coverwise_ai import settings
from coverwise_ai.embeddings import get_embedding_model
from coverwise_common import config

from . import store
from .models import Chunk

RRF_K = 60


def candidate_k() -> int:
    return int(config.env("RAG_CANDIDATES", "20"))


def context_size() -> int:
    return int(config.env("RAG_CONTEXT_CHUNKS", "6"))


def min_similarity() -> float:
    # Real embeddings score relevant text higher than the hashed fake ones, so defaults differ by provider.
    default = "0.30" if settings.provider() == "azure" else "0.15"
    return float(config.env("RAG_MIN_SIMILARITY", default))


def relative_cutoff() -> float:
    # Also drop vector hits far weaker than the best one: they add noise the model may quote from.
    return float(config.env("RAG_RELATIVE_CUTOFF", "0.5"))


def max_per_document() -> int:
    # Spread the context across documents so one long document can't crowd out a better answer elsewhere.
    return int(config.env("RAG_MAX_PER_DOCUMENT", "3"))


_TITLE_SUFFIX = re.compile(r"\s+(policy wording|policy document|brochure|prospectus)$")


def _phrase(text: str) -> str:
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split()) + " "


def named_documents(db: Session, query: str, visibility: list[str]) -> list[int]:
    """Plan documents whose plan name appears in the question ("...in Meridian Family Floater?").

    Several plans share near-identical clauses (no-claim bonus, waiting periods), so without this the best-matching
    clause can come from a different plan than the one asked about.
    """
    q = _phrase(query)
    return [
        doc_id
        for doc_id, title in store.plan_documents(db, visibility)
        if _phrase(_TITLE_SUFFIX.sub("", title.lower())) in q
    ]


def visibility_for(role: str) -> list[str]:
    return ["customer", "admin"] if role == "admin" else ["customer"]


@dataclass
class Hit:
    chunk: Chunk
    score: float
    similarity: float
    vector_rank: int | None
    keyword_rank: int | None


def search(
    db: Session,
    query: str,
    role: str,
    category: str | None = None,
    plan_id: int | None = None,
    top_n: int | None = None,
) -> list[Hit]:
    filters = store.Filters(visibility=visibility_for(role), category=category, plan_id=plan_id)
    if plan_id is None:
        filters.document_ids = named_documents(db, query, filters.visibility) or None
    qvec = get_embedding_model().embed([query])[0]
    k = candidate_k()
    vec = store.vector_search(db, qvec, filters, k)
    kw = store.keyword_search(db, query, filters, k)

    sims = dict(vec)
    sims.update(store.similarities(db, [i for i in kw if i not in sims], qvec))
    vrank = {cid: r for r, (cid, _) in enumerate(vec, start=1)}
    krank = {cid: r for r, cid in enumerate(kw, start=1)}
    scores: dict[int, float] = {}
    for cid in set(vrank) | set(krank):
        scores[cid] = sum(1.0 / (RRF_K + rank[cid]) for rank in (vrank, krank) if cid in rank)

    threshold = min_similarity()
    if not sims or max(sims.values()) < threshold:
        return []  # nothing clearly relevant: the assistant refuses without calling the model
    floor = max(threshold, max(sims.values()) * relative_cutoff())
    ranked = sorted(scores, key=scores.get, reverse=True)
    candidates = [cid for cid in ranked if sims.get(cid, 0.0) >= floor or krank.get(cid, 99) <= 3]
    chunks = store.load_chunks(db, candidates)
    limit, per_doc = top_n or context_size(), max_per_document()
    kept, seen_text, doc_counts = [], set(), {}
    for cid in candidates:
        chunk = chunks.get(cid)
        if chunk is None:
            continue
        text_key = " ".join(chunk.content.lower().split())
        if text_key in seen_text or doc_counts.get(chunk.document_id, 0) >= per_doc:
            continue  # duplicate text (e.g. the same clause in two uploads) or too many from one document
        seen_text.add(text_key)
        doc_counts[chunk.document_id] = doc_counts.get(chunk.document_id, 0) + 1
        kept.append(cid)
        if len(kept) == limit:
            break
    return [Hit(chunks[c], scores[c], sims.get(c, 0.0), vrank.get(c), krank.get(c)) for c in kept]
