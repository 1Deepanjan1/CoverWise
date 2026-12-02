"""Hybrid retrieval: vector + keyword search, Reciprocal Rank Fusion, relevance gate."""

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
    ranked = sorted(scores, key=scores.get, reverse=True)
    kept = [cid for cid in ranked if sims.get(cid, 0.0) >= threshold or krank.get(cid, 99) <= 3]
    kept = kept[: top_n or context_size()]
    chunks = store.load_chunks(db, kept)
    return [Hit(chunks[c], scores[c], sims.get(c, 0.0), vrank.get(c), krank.get(c)) for c in kept if c in chunks]
