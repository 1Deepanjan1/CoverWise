import hashlib
import re
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from coverwise_ai.storage import get_blob_store
from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin
from coverwise_common.text import clean_text

from . import clients
from .database import database
from .ingest import run_ingestion
from .models import Document, DocumentVersion
from .schemas import DocumentOut

router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DocType = Literal["policy_wording", "brochure", "claims_guide", "faq", "internal_guideline"]
CategoryT = Literal["health", "life", "motor", "travel"]
Visibility = Literal["customer", "admin"]


def _visible(doc: Document, user: CurrentUser) -> bool:
    """Admins see everything; customers see active, customer-visible documents only."""
    return user.is_admin or (doc.is_active and doc.visibility == "customer")


def _get_visible(db: Session, document_id: int, user: CurrentUser) -> Document:
    doc = db.get(Document, document_id)
    if not doc or not _visible(doc, user):
        raise ApiError(404, "Document not found")
    return doc


def _read_pdf(file: UploadFile) -> tuple[bytes, str]:
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "PDF files are limited to 20 MB", "PAYLOAD_TOO_LARGE")
    if not data.startswith(b"%PDF-"):  # check the file signature, not just the name or content type
        raise ApiError(400, "Only PDF files are accepted", "INVALID_FILE")
    name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "document.pdf")[:120]
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return data, name


def _new_version(db: Session, doc: Document, data: bytes, filename: str, user: CurrentUser) -> DocumentVersion:
    digest = hashlib.sha256(data).hexdigest()
    next_version = (
        db.scalar(select(func.max(DocumentVersion.version)).where(DocumentVersion.document_id == doc.id)) or 0
    ) + 1
    key = get_blob_store().put(f"documents/{doc.id}/v{next_version}-{digest[:12]}.pdf", data)
    version = DocumentVersion(
        document_id=doc.id,
        version=next_version,
        filename=filename,
        sha256=digest,
        size_bytes=len(data),
        storage_key=key,
        uploaded_by=user.id,
    )
    db.add(version)
    return version


@router.post("", response_model=DocumentOut, status_code=202)
def upload_document(
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(min_length=3, max_length=200),
    doc_type: DocType = Form(...),
    visibility: Visibility = Form("customer"),
    category: CategoryT | None = Form(None),
    plan_id: int | None = Form(None, gt=0),
    provider: str | None = Form(None, max_length=100),
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    data, filename = _read_pdf(file)
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.scalar(
        select(DocumentVersion).join(Document).where(DocumentVersion.sha256 == digest, Document.is_active)
    )
    if duplicate:
        raise ApiError(409, f"This file is already uploaded as document {duplicate.document_id}", "DUPLICATE_DOCUMENT")
    doc = Document(
        title=clean_text(title),
        doc_type=doc_type,
        category=category,
        plan_id=plan_id,
        provider=clean_text(provider) if provider else None,
        visibility=visibility,
        created_by=user.id,
    )
    db.add(doc)
    db.flush()
    version = _new_version(db, doc, data, filename, user)
    db.commit()
    background.add_task(run_ingestion, version.id, request.state.request_id)
    db.refresh(doc)
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(
    category: CategoryT | None = Query(None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    stmt = select(Document).order_by(Document.id)
    if category:
        stmt = stmt.where(Document.category == category)
    if not user.is_admin:
        stmt = stmt.where(Document.is_active, Document.visibility == "customer")
    return db.scalars(stmt).all()


@router.get("/index-status")
def index_status(request: Request, user: CurrentUser = Depends(require_admin)):
    """Embedding spaces in the search index (P6): after switching AI_PROVIDER or the embedding model, every active
    document must be reindexed; `stale_documents` lists those still embedded by the previous model."""
    return clients.index_status(request.state.request_id)


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    return _get_visible(db, document_id, user)


@router.get("/{document_id}/file")
def download_file(
    document_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    doc = _get_visible(db, document_id, user)
    version = next((v for v in doc.versions if v.version == doc.current_version), None)
    if version is None:
        raise ApiError(404, "Document file not available yet")
    return Response(
        content=get_blob_store().get(version.storage_key),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{version.filename}"', "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{document_id}/versions", response_model=DocumentOut, status_code=202)
def upload_new_version(
    document_id: int,
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    doc = _get_visible(db, document_id, user)
    data, filename = _read_pdf(file)
    version = _new_version(db, doc, data, filename, user)
    db.commit()
    background.add_task(run_ingestion, version.id, request.state.request_id)
    db.refresh(doc)
    return doc


@router.post("/{document_id}/reindex", response_model=DocumentOut, status_code=202)
def reindex(
    document_id: int,
    request: Request,
    background: BackgroundTasks,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    doc = _get_visible(db, document_id, user)
    if not doc.versions:
        raise ApiError(409, "Document has no uploaded file", "INVALID_STATE")
    latest = doc.versions[-1]
    latest.status = "QUEUED"
    db.commit()
    background.add_task(run_ingestion, latest.id, request.state.request_id)
    db.refresh(doc)
    return doc


@router.post("/{document_id}/deactivate", response_model=DocumentOut)
def deactivate(
    document_id: int,
    request: Request,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    doc = _get_visible(db, document_id, user)
    clients.deactivate_document(doc.id, request.state.request_id)  # remove from search first
    doc.is_active = False
    db.commit()
    db.refresh(doc)
    return doc
