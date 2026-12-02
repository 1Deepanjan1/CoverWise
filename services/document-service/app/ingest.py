"""Ingestion pipeline for one document version: load file → extract → chunk → index in rag-service.

Phase 1 runs it in-process as a FastAPI background task; Phase 3 moves it to a Celery worker.
"""

import logging
from datetime import UTC, datetime

from coverwise_ai.storage import get_blob_store
from coverwise_common.errors import ApiError

from . import clients
from .chunker import chunk_document
from .database import database
from .extract import ExtractionError, extract_pages
from .models import DocumentVersion

logger = logging.getLogger("document.ingest")


def run_ingestion(version_id: int, request_id: str | None = None) -> None:
    with database.SessionLocal() as db:
        version = db.get(DocumentVersion, version_id)
        if version is None:
            return
        doc = version.document
        version.status, version.error = "PROCESSING", None
        db.commit()
        try:
            pages = extract_pages(get_blob_store().get(version.storage_key))
            chunks = chunk_document(pages)
            result = clients.index_chunks(
                {
                    "document_id": doc.id,
                    "version": version.version,
                    "title": doc.title,
                    "doc_type": doc.doc_type,
                    "category": doc.category,
                    "plan_id": doc.plan_id,
                    "provider": doc.provider,
                    "visibility": doc.visibility,
                    "chunks": chunks,
                },
                request_id,
            )
            version.page_count = len(pages)
            version.chunk_count = result.get("indexed", len(chunks))
            version.flagged_chunks = result.get("flagged", 0)
            version.status = "INDEXED"
            version.indexed_at = datetime.now(UTC)
            doc.current_version = version.version
            doc.is_active = True
            logger.info(
                "document_indexed",
                extra={
                    "document_id": doc.id,
                    "version": version.version,
                    "chunks": version.chunk_count,
                    "flagged": version.flagged_chunks,
                },
            )
        except ExtractionError as exc:
            version.status, version.error = "FAILED", str(exc)
        except ApiError as exc:
            version.status, version.error = "FAILED", f"Indexing failed: {exc.detail}"
        except Exception as exc:  # noqa: BLE001 - never leave a version stuck in PROCESSING
            logger.error("ingestion_error", extra={"document_id": doc.id, "error_type": type(exc).__name__})
            version.status, version.error = "FAILED", "Unexpected error during ingestion"
        db.commit()
