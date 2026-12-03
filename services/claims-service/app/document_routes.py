"""Claim supporting documents: upload, status, download, automatic checks and manual review.

Access rules:
- Customers upload to their own open claims (SUBMITTED / UNDER_REVIEW), up to 5 files of at most 5 MB each.
  They can see and download their own documents.
- Admins see, download, recheck and manually verify or reject any document.
- Automatic checks never change a claim's status. Approving or rejecting a claim is always an admin action.
"""

import hashlib
import logging
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin
from coverwise_common.text import clean_text

from . import clients, doc_files, verification
from .database import database
from .models import Claim, ClaimDocument, ClaimEvent

logger = logging.getLogger("claims.documents")
router = APIRouter(prefix="/claims", tags=["claim documents"])

DocType = Literal[
    "invoice", "hospital_bill", "discharge_summary", "prescription", "repair_estimate", "police_report", "other"
]
UPLOAD_STATUSES = ("SUBMITTED", "UNDER_REVIEW")
OCR_TEXT_LIMIT = 20_000  # characters stored for reviewers
OCR_PREVIEW_LIMIT = 4_000  # characters returned to admins in the API


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int
    doc_type: str
    filename: str
    content_type: str
    size_bytes: int
    verification_status: str
    extracted: dict | None
    findings: list | None
    checked_at: datetime | None = None
    review_decision: str | None
    review_note: str | None
    reviewed_at: datetime | None = None
    created_at: datetime


class AdminDocumentOut(DocumentOut):
    sha256: str
    ocr_engine: str | None
    ocr_text_preview: str | None = None


class DocumentList(BaseModel):
    documents: list[AdminDocumentOut] | list[DocumentOut]
    summary: dict


class DocumentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["VERIFIED", "REJECTED"]
    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v)


def _out(doc: ClaimDocument, admin: bool) -> DocumentOut:
    if not admin:
        return DocumentOut.model_validate(doc)
    out = AdminDocumentOut.model_validate(doc)
    out.ocr_text_preview = (doc.ocr_text or "")[:OCR_PREVIEW_LIMIT] or None
    return out


def _claim_for(db: Session, claim_id: int, user: CurrentUser) -> Claim:
    claim = db.get(Claim, claim_id)
    if not claim or (claim.user_id != user.id and not user.is_admin):
        raise ApiError(404, "Claim not found")
    return claim


def _document(db: Session, claim: Claim, doc_id: int) -> ClaimDocument:
    doc = db.get(ClaimDocument, doc_id)
    if not doc or doc.claim_id != claim.id:
        raise ApiError(404, "Document not found")
    return doc


# ---------------------------------------------------------------- processing (background)


def _context(claim: Claim, policy: dict) -> verification.ClaimContext:
    def as_date(value):
        return date.fromisoformat(value) if isinstance(value, str) else value

    return verification.ClaimContext(
        insured_name=policy.get("insured_name") or "",
        nominee_name=policy.get("nominee_name") if claim.claim_type == "death" else None,
        incident_date=claim.incident_date,
        amount_claimed=claim.amount_claimed,
        sum_insured=float(policy.get("sum_insured") or 0) or float("inf"),
        policy_start=as_date(policy.get("start_date")),
        policy_end=as_date(policy.get("end_date")),
        claim_type=claim.claim_type,
    )


def process_document(doc_id: int, request_id: str | None = None) -> None:
    """OCR + checks for one document. Any failure leaves it in MANUAL_REVIEW with a reason (never lost)."""
    from .ocr import get_ocr_engine

    with database.SessionLocal() as db:
        doc = db.get(ClaimDocument, doc_id)
        if not doc:
            return
        claim = db.get(Claim, doc.claim_id)
        try:
            data = doc_files.get_store().get(doc.storage_key)
            result = get_ocr_engine().extract(data, doc.storage_key.rsplit(".", 1)[-1])
            policy = clients.get_policy(claim.policy_id, request_id)
            rows = db.execute(
                select(
                    ClaimDocument.claim_id, ClaimDocument.user_id, ClaimDocument.sha256, ClaimDocument.extracted
                ).where(ClaimDocument.id != doc.id)
            ).all()
            others = [
                verification.OtherDocument(
                    claim_id=r.claim_id,
                    same_user=r.user_id == doc.user_id,
                    sha256=r.sha256,
                    invoice_number=(r.extracted or {}).get("invoice_number"),
                    provider=(r.extracted or {}).get("provider"),
                )
                for r in rows
            ]
            status, fields, findings = verification.check_document(
                result.text, doc.doc_type, _context(claim, policy), doc.sha256, others, result.notes
            )
            doc.ocr_engine, doc.ocr_text = result.engine, result.text[:OCR_TEXT_LIMIT]
            doc.extracted, doc.findings, doc.verification_status = fields, findings, status
        except Exception:  # noqa: BLE001 - checks are best effort; a person reviews instead
            logger.exception("document_check_failed", extra={"document_id": doc.id})
            doc.verification_status = verification.REVIEW
            doc.findings = [
                {
                    "code": "CHECK_FAILED",
                    "severity": "review",
                    "message": "Automatic checks could not be completed. Please review the document manually.",
                }
            ]
        doc.checked_at = verification.now()
        db.commit()
        logger.info("document_checked", extra={"document_id": doc.id, "status": doc.verification_status})


# ---------------------------------------------------------------- endpoints


@router.post("/{claim_id}/documents", response_model=DocumentOut, status_code=201)
def upload_document(
    claim_id: int,
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: DocType = Form("invoice"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    claim = db.get(Claim, claim_id)
    if not claim or claim.user_id != user.id:  # only the claim's owner uploads
        raise ApiError(404, "Claim not found")
    if claim.status not in UPLOAD_STATUSES:
        raise ApiError(409, f"Documents can't be added to a claim that is {claim.status}", "INVALID_STATE")
    existing = db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id)).all()
    if len(existing) >= doc_files.MAX_DOCUMENTS_PER_CLAIM:
        raise ApiError(409, f"A claim can have at most {doc_files.MAX_DOCUMENTS_PER_CLAIM} documents", "LIMIT_REACHED")

    validated = doc_files.validate_upload(file.file.read(doc_files.MAX_FILE_BYTES + 1), file.filename)
    digest = hashlib.sha256(validated.data).hexdigest()
    if any(d.sha256 == digest for d in existing):
        raise ApiError(409, "This file is already attached to the claim", "CONFLICT")

    key = doc_files.get_store().put(doc_files.new_storage_key(claim.id, validated.kind), validated.data)
    doc = ClaimDocument(
        claim_id=claim.id,
        user_id=user.id,
        doc_type=doc_type,
        filename=validated.filename,
        content_type=validated.content_type,
        size_bytes=len(validated.data),
        sha256=digest,
        storage_key=key,
        verification_status=verification.PENDING,
    )
    db.add(doc)
    claim.events.append(
        ClaimEvent(
            status=claim.status, note=f"Supporting document uploaded: {validated.filename}", actor_role="customer"
        )
    )
    db.commit()
    db.refresh(doc)
    background.add_task(process_document, doc.id, request.state.request_id)
    logger.info("document_uploaded", extra={"claim_id": claim.id, "document_id": doc.id})
    return doc


@router.get("/{claim_id}/documents", response_model=DocumentList)
def list_documents(
    claim_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    claim = _claim_for(db, claim_id, user)
    docs = db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id).order_by(ClaimDocument.id)).all()
    outs = [_out(d, user.is_admin) for d in docs]
    summary = verification.claim_summary(claim.amount_claimed, [o.model_dump() for o in outs])
    return {"documents": outs, "summary": summary}


@router.get("/{claim_id}/documents/{doc_id}/file")
def download_document(
    claim_id: int, doc_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    doc = _document(db, _claim_for(db, claim_id, user), doc_id)
    data = doc_files.get_store().get(doc.storage_key)
    return Response(
        content=data,
        media_type=doc.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{doc.filename}"',  # never rendered inline by the browser
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/{claim_id}/documents/{doc_id}/review", response_model=AdminDocumentOut)
def review_document(
    claim_id: int,
    doc_id: int,
    body: DocumentReview,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    claim = _claim_for(db, claim_id, admin)
    doc = _document(db, claim, doc_id)
    if body.decision == "REJECTED" and not body.note:
        raise ApiError(400, "A note is required when rejecting a document")
    doc.review_decision, doc.review_note, doc.reviewed_at = body.decision, body.note, verification.now()
    label = "verified" if body.decision == "VERIFIED" else "not accepted"
    note = f"Document {doc.filename} {label} by the claims team" + (f": {body.note}" if body.note else "")
    claim.events.append(ClaimEvent(status=claim.status, note=note[:500], actor_role="admin"))
    db.commit()
    db.refresh(doc)
    logger.info("document_reviewed", extra={"document_id": doc.id, "decision": body.decision})
    return _out(doc, admin=True)


@router.post("/{claim_id}/documents/{doc_id}/recheck", response_model=AdminDocumentOut)
def recheck_document(
    claim_id: int,
    doc_id: int,
    request: Request,
    background: BackgroundTasks,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    doc = _document(db, _claim_for(db, claim_id, admin), doc_id)
    doc.verification_status = verification.PENDING
    db.commit()
    db.refresh(doc)
    background.add_task(process_document, doc.id, request.state.request_id)
    return _out(doc, admin=True)
