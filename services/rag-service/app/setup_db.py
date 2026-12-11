"""Database objects SQLAlchemy can't express portably: pgvector extension, HNSW + full-text indexes, SQLite FTS5."""

from sqlalchemy import select, text

from coverwise_ai.settings import FAKE_EMBEDDING_SPACE
from coverwise_common.db import Database

from . import threads
from .models import IndexState


def before_create(database: Database) -> None:
    if database.engine.dialect.name == "postgresql":
        with database.engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


def _add_embedding_space(conn, postgres: bool) -> None:
    """P6 migration for indexes created before embedding spaces existed. Those chunks were all made by the fake
    provider (Azure was never configured before P6), so they are labelled as such."""
    if postgres:
        conn.execute(
            text(f"ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_space VARCHAR(80) NOT NULL "
                 f"DEFAULT '{FAKE_EMBEDDING_SPACE}'")
        )  # fmt: skip
    else:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(chunks)"))}
        if "embedding_space" not in columns:
            conn.execute(
                text(f"ALTER TABLE chunks ADD COLUMN embedding_space VARCHAR(80) NOT NULL "
                     f"DEFAULT '{FAKE_EMBEDDING_SPACE}'")
            )  # fmt: skip
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chunks_embedding_space ON chunks (embedding_space)"))


def after_create(database: Database) -> None:
    with database.engine.begin() as conn:
        _add_embedding_space(conn, database.engine.dialect.name == "postgresql")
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
    threads.cleanup_if_due(database.SessionLocal, force=True)  # P7 retention of assistant threads
