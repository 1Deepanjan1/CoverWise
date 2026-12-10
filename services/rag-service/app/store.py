"""Knowledge index: write chunks and run vector + keyword search on SQLite or PostgreSQL/pgvector.

All SQL uses bound parameters. Keyword queries are built only from alphanumeric tokens.
"""

from dataclasses import dataclass

import numpy as np
from sqlalchemy import bindparam, delete, select, text, update
from sqlalchemy.orm import Session

from coverwise_ai import settings as ai_settings
from coverwise_ai.embeddings import tokenize

from .database import IS_POSTGRES
from .models import Chunk, IndexState


@dataclass
class Filters:
    visibility: list[str]
    category: str | None = None
    plan_id: int | None = None
    document_ids: list[int] | None = None  # plan documents the question names; general guides stay eligible


def vector_literal(vec) -> str:
    """pgvector text input format: '[0.1,0.2,...]' (bound as a parameter, then CAST(:q AS vector))."""
    return "[" + ",".join(f"{float(x):.7g}" for x in vec) + "]"


def bump_index_version(db: Session) -> None:
    db.execute(update(IndexState).where(IndexState.id == 1).values(version=IndexState.version + 1))


def index_version(db: Session) -> int:
    return db.scalar(select(IndexState.version).where(IndexState.id == 1)) or 1


def replace_document(db: Session, rows: list[Chunk]) -> None:
    """Swap all chunks of a document for the new version in one transaction (atomic activation)."""
    document_id = rows[0].document_id
    old_ids = db.scalars(select(Chunk.id).where(Chunk.document_id == document_id)).all()
    if old_ids and not IS_POSTGRES:
        db.execute(
            text("DELETE FROM chunks_fts WHERE rowid IN :ids").bindparams(bindparam("ids", expanding=True)),
            {"ids": list(old_ids)},
        )
    db.execute(delete(Chunk).where(Chunk.document_id == document_id))
    db.add_all(rows)
    db.flush()
    if not IS_POSTGRES:
        db.execute(
            text("INSERT INTO chunks_fts(rowid, body) VALUES (:id, :body)"),
            [{"id": r.id, "body": f"{r.title} {r.section} {r.content}"} for r in rows],
        )
    bump_index_version(db)
    db.commit()


def deactivate_document(db: Session, document_id: int) -> int:
    ids = db.scalars(select(Chunk.id).where(Chunk.document_id == document_id)).all()
    if ids and not IS_POSTGRES:
        db.execute(
            text("DELETE FROM chunks_fts WHERE rowid IN :ids").bindparams(bindparam("ids", expanding=True)),
            {"ids": list(ids)},
        )
    db.execute(delete(Chunk).where(Chunk.document_id == document_id))
    bump_index_version(db)
    db.commit()
    return len(ids)


def _filter_sql(f: Filters, alias: str = "") -> tuple[str, dict]:
    p = f"{alias}." if alias else ""
    sql = f"{p}is_active AND NOT {p}flagged AND {p}visibility IN :vis"
    params: dict = {"vis": f.visibility}
    if f.category:
        sql += f" AND ({p}category = :cat OR {p}category IS NULL)"  # general guides apply to every category
        params["cat"] = f.category
    if f.plan_id:
        sql += f" AND ({p}plan_id = :pid OR {p}plan_id IS NULL)"
        params["pid"] = f.plan_id
    if f.document_ids:
        sql += f" AND ({p}document_id IN :docs OR {p}plan_id IS NULL)"
        params["docs"] = f.document_ids
    return sql, params


def _bind(sql, params: dict):
    """Expand the list parameters (IN clauses) present in this query."""
    return sql.bindparams(*(bindparam(name, expanding=True) for name in ("vis", "docs") if name in params))


def plan_documents(db: Session, visibility: list[str]) -> list[tuple[int, str]]:
    """(document_id, title) of active plan-specific documents, for matching plan names in questions."""
    rows = db.execute(
        select(Chunk.document_id, Chunk.title)
        .where(Chunk.is_active, Chunk.plan_id.is_not(None), Chunk.visibility.in_(visibility))
        .distinct()
    ).all()
    return [(r[0], r[1]) for r in rows]


def _keyword_terms(query: str) -> list[str]:
    return list(dict.fromkeys(t for t in tokenize(query) if t.isalnum()))[:20]


def vector_search(
    db: Session, qvec: list[float], f: Filters, k: int, space: str | None = None
) -> list[tuple[int, float]]:
    """Return [(chunk_id, cosine_similarity)] best first, among chunks embedded in the query's embedding space."""
    where, params = _filter_sql(f)
    where += " AND embedding_space = :space"  # never compare vectors made by different models
    params["space"] = space or ai_settings.embedding_space()
    if IS_POSTGRES:
        db.execute(text("SET LOCAL hnsw.ef_search = 80"))
        try:  # pgvector >= 0.8 keeps recall high when filters remove many neighbours
            db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        except Exception:  # noqa: BLE001 - older pgvector: fall back silently
            db.rollback()
        # `where` is built only from constant column names (_filter_sql); every value is a bound parameter.
        sql = text(
            f"SELECT id, 1 - (embedding <=> CAST(:q AS vector)) AS sim FROM chunks WHERE {where} "  # noqa: S608
            "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
        )
        rows = db.execute(_bind(sql, params), {**params, "q": vector_literal(qvec), "k": k}).all()
        return [(r[0], float(r[1])) for r in rows]
    sql = text(f"SELECT id, embedding FROM chunks WHERE {where}")  # noqa: S608 - constant fragment
    rows = db.execute(_bind(sql, params), params).all()
    if not rows:
        return []
    ids = np.array([r[0] for r in rows])
    matrix = np.vstack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
    sims = matrix @ np.asarray(qvec, dtype=np.float32)
    order = np.argsort(-sims)[:k]
    return [(int(ids[i]), float(sims[i])) for i in order]


def keyword_search(db: Session, query: str, f: Filters, k: int) -> list[int]:
    """Return chunk ids ranked by full-text relevance (any query term may match)."""
    terms = _keyword_terms(query)
    if not terms:
        return []
    where, params = _filter_sql(f, "c")  # constant column names only; values are bound below
    if IS_POSTGRES:
        sql = text(
            f"SELECT c.id FROM chunks c WHERE c.content_tsv @@ to_tsquery('english', :tsq) AND {where} "  # noqa: S608
            "ORDER BY ts_rank_cd(c.content_tsv, to_tsquery('english', :tsq)) DESC LIMIT :k"
        )
        params["tsq"] = " | ".join(terms)  # alphanumeric tokens only, passed as a bound parameter
    else:
        sql = text(
            "SELECT c.id FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "  # noqa: S608 - constant fragment
            f"WHERE chunks_fts MATCH :m AND {where} ORDER BY bm25(chunks_fts) LIMIT :k"
        )
        params["m"] = " OR ".join(f'"{t}"' for t in terms)
    rows = db.execute(_bind(sql, params), {**params, "k": k}).all()
    return [r[0] for r in rows]


def similarities(db: Session, ids: list[int], qvec: list[float], space: str | None = None) -> dict[int, float]:
    """Cosine similarity for chunks in the query's embedding space; chunks from another space get none."""
    if not ids:
        return {}
    space = space or ai_settings.embedding_space()
    if IS_POSTGRES:
        sql = text(
            "SELECT id, 1 - (embedding <=> CAST(:q AS vector)) FROM chunks "
            "WHERE id IN :ids AND embedding_space = :space"
        )
        rows = db.execute(
            sql.bindparams(bindparam("ids", expanding=True)), {"ids": ids, "q": vector_literal(qvec), "space": space}
        ).all()
        return {r[0]: float(r[1]) for r in rows}
    rows = db.execute(select(Chunk.id, Chunk.embedding).where(Chunk.id.in_(ids), Chunk.embedding_space == space)).all()
    q = np.asarray(qvec, dtype=np.float32)
    return {r[0]: float(np.asarray(r[1], dtype=np.float32) @ q) for r in rows}


def load_chunks(db: Session, ids: list[int]) -> dict[int, Chunk]:
    return {c.id: c for c in db.scalars(select(Chunk).where(Chunk.id.in_(ids)))}


def index_status(db: Session) -> dict:
    """Active chunks and documents per embedding space. `mixed` = some active documents still need a reindex."""
    current = ai_settings.embedding_space()
    rows = db.execute(
        text(
            "SELECT embedding_space, COUNT(*), COUNT(DISTINCT document_id) FROM chunks "
            "WHERE is_active GROUP BY embedding_space"
        )
    ).all()
    spaces = {r[0]: {"chunks": int(r[1]), "documents": int(r[2])} for r in rows}
    stale = sorted(
        {
            r[0]
            for r in db.execute(
                text("SELECT DISTINCT document_id FROM chunks WHERE is_active AND embedding_space <> :space"),
                {"space": current},
            ).all()
        }
    )
    return {
        "current_space": current,
        "spaces": spaces,
        "stale_documents": stale,
        "mixed": bool(stale),
        "ready": not stale and current in spaces,
    }
