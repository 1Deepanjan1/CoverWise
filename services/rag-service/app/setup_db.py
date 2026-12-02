"""Database objects SQLAlchemy can't express portably: pgvector extension, HNSW + full-text indexes, SQLite FTS5."""

from sqlalchemy import select, text

from coverwise_common.db import Database

from .models import IndexState


def before_create(database: Database) -> None:
    if database.engine.dialect.name == "postgresql":
        with database.engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


def after_create(database: Database) -> None:
    with database.engine.begin() as conn:
        if database.engine.dialect.name == "postgresql":
            conn.execute(
                text(
                    "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS content_tsv tsvector GENERATED ALWAYS AS "
                    "(to_tsvector('english', title || ' ' || section || ' ' || content)) STORED"
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chunks_tsv ON chunks USING gin (content_tsv)"))
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_chunks_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) "
                    "WITH (m = 16, ef_construction = 64)"
                )
            )
        else:
            conn.execute(text("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(body, tokenize='porter')"))
    with database.SessionLocal() as db:
        if db.scalar(select(IndexState).where(IndexState.id == 1)) is None:
            db.add(IndexState(id=1, version=1))
            db.commit()
