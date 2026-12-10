"""Digital KYC: identity document upload, automatic checks, and manual admin approval.

Access rules:
- Customers submit and see only their own KYC. A submission needs explicit consent, a profile with name and
  date of birth, and one PDF/JPG/PNG of at most 5 MB.
- One open submission at a time. A new one is allowed only after a rejection, up to MAX_SUBMISSIONS in total.
- Admins list, view, download, re-check, and verify or reject submissions. Automatic checks never decide.
- OCR text (masked), file hash and admin-only finding details are never returned to customers.

Protection of the documents themselves:
- Files are encrypted at rest (AES-256-GCM, coverwise_common.crypto) under random keys; the customer's original
  file name is never kept (it can contain a name or ID number).
- Every admin view and download is logged (admin id + submission id only).
- Retention: once decided, the file and the masked OCR text are deleted after KYC_RETENTION_DAYS_REJECTED
  (default 30) or KYC_RETENTION_DAYS_VERIFIED (default 365) days. The decision, masked ID and keyed hash stay, so
  duplicate detection keeps working. Runs at service start and via POST /customers/kyc/retention/run (admin).

This is a SIMULATED verification for a fictional marketplace: it is not connected to any government identity
system (UIDAI, NSDL/Income Tax, Passport Seva, Parivahan) and does not establish anyone's real identity.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_ai.storage import LocalBlobStore
from coverwise_common import config
from coverwise_common.crypto import FileCipher, is_encrypted
from coverwise_common.errors import ApiError
from coverwise_common.http import notify
from coverwise_common.security import CurrentUser, get_current_user, require_admin, require_internal
from coverwise_common.text import clean_text
from coverwise_common.uploads import MAX_FILE_BYTES, validate_upload

from . import kyc_assessment, kyc_checks
from .database import database
from .models import Customer, KycSubmission

logger = logging.getLogger("customer.kyc")
router = APIRouter(prefix="/customers", tags=["kyc"])
internal = APIRouter(prefix="/internal/customers", tags=["internal"], dependencies=[Depends(require_internal)])

DocType = Literal["PAN", "AADHAAR", "PASSPORT", "DRIVING_LICENCE"]
MAX_SUBMISSIONS = 5
OCR_TEXT_LIMIT = 20_000
OCR_PREVIEW_LIMIT = 4_000


VERIFICATION_TYPE = "SIMULATED"  # never an official government identity check
PURGED = ""  # storage_key of a submission whose file was deleted under the retention policy


def get_store() -> LocalBlobStore:
    """KYC files are kept apart from everything else (KYC_DOCUMENTS_DIR, a Docker volume in containers)."""
    return LocalBlobStore(config.env("KYC_DOCUMENTS_DIR", str(config.REPO_ROOT / "data" / "kyc-documents")))


def save_file(key: str, data: bytes) -> str:
    return get_store().put(key, FileCipher.from_env().encrypt(data, key))


def load_file(key: str) -> bytes:
    blob = get_store().get(key)
    # Files written before encryption was added (local development only) are read as they are.
    return FileCipher.from_env().decrypt(blob, key) if is_encrypted(blob) else blob


def retention_days() -> dict[str, int]:
    return {
        "REJECTED": int(config.env("KYC_RETENTION_DAYS_REJECTED", "30")),
        "VERIFIED": int(config.env("KYC_RETENTION_DAYS_VERIFIED", "365")),
    }


def purge_expired(db: Session, now: datetime | None = None) -> int:
    """Delete files and OCR text of decided submissions past their retention period. Returns how many."""
    now = (now or kyc_checks.now()).replace(tzinfo=None)
    days = retention_days()
    purged = 0
    decided = select(KycSubmission).where(
        KycSubmission.review_decision.is_not(None), KycSubmission.storage_key != PURGED
    )
    for sub in db.scalars(decided):
        limit = days.get(sub.review_decision or "")
        reviewed = sub.reviewed_at.replace(tzinfo=None) if sub.reviewed_at else None
        if reviewed is None or limit is None or reviewed > now - timedelta(days=limit):
            continue
        try:
            get_store().delete(sub.storage_key)
        except ValueError:
            pass  # invalid key: nothing on disk to delete
        sub.storage_key, sub.ocr_text_masked = PURGED, None
        purged += 1
    if purged:
        db.commit()
        logger.info("kyc_retention_purged", extra={"count": purged})
    return purged


def purge_on_startup(db_handle) -> None:
    with db_handle.SessionLocal() as db:
        purge_expired(db)


class KycOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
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
    file_available: bool = True  # False once the file was deleted under the retention policy


class AdminKycOut(KycOut):
    user_id: int
    customer_name: str | None = None
    customer_email: str | None = None
    profile_date_of_birth: str | None = None
    sha256: str
    ocr_engine: str | None
    ocr_text_preview: str | None = None


class KycStatus(BaseModel):
    status: str  # NOT_SUBMITTED / PENDING / UNDER_REVIEW / VERIFIED / REJECTED
    can_submit: bool
    reason: str | None = None
    submissions: list[KycOut]
    disclaimer: str = kyc_checks.DISCLAIMER
    verification_type: str = VERIFICATION_TYPE


class KycReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["VERIFIED", "REJECTED"]
    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v) or None


def _customer_out(sub: KycSubmission) -> KycOut:
    out = KycOut.model_validate(sub)
    out.findings = kyc_checks.customer_findings(sub.findings)
    out.file_available = sub.storage_key != PURGED
    return out


def _admin_out(db: Session, sub: KycSubmission, preview: bool = False) -> AdminKycOut:
    out = AdminKycOut.model_validate(sub)
    out.file_available = sub.storage_key != PURGED
    customer = db.scalar(select(Customer).where(Customer.user_id == sub.user_id))
    if customer:
        out.customer_name, out.customer_email = customer.full_name, customer.email
        out.profile_date_of_birth = customer.date_of_birth.isoformat() if customer.date_of_birth else None
    if preview and sub.ocr_text_masked:
        out.ocr_text_preview = sub.ocr_text_masked[:OCR_PREVIEW_LIMIT]
    return out


def _submissions(db: Session, user_id: int) -> list[KycSubmission]:
    return list(db.scalars(select(KycSubmission).where(KycSubmission.user_id == user_id).order_by(KycSubmission.id)))


def _can_submit(subs: list[KycSubmission]) -> tuple[bool, str | None]:
    if not subs:
        return True, None
    latest = subs[-1]
    if latest.review_decision == "VERIFIED":
        return False, "Your identity is already verified."
    if latest.review_decision != "REJECTED":
        return False, "Your document is being reviewed. You can submit again only if it is not accepted."
    if len(subs) >= MAX_SUBMISSIONS:
        return False, "Too many attempts. Please contact CoverWise support."
    return True, None


def kyc_locked(db: Session, user_id: int) -> bool:
    """Name and date of birth can't change while KYC is open or verified (they are what was checked)."""
    subs = _submissions(db, user_id)
    return bool(subs) and subs[-1].review_decision != "REJECTED"


def process_submission(submission_id: int) -> None:
    """Background task: OCR → extract → cross-check. Any failure sends the document to manual review."""
    from coverwise_common.ocr import get_ocr_engine

    with database.SessionLocal() as db:
        sub = db.get(KycSubmission, submission_id)
        if sub is None:
            return
        try:
            data = load_file(sub.storage_key)
            result = get_ocr_engine().extract(data, sub.content_type.split("/")[-1].replace("jpeg", "jpg"))
            customer = db.scalar(select(Customer).where(Customer.user_id == sub.user_id))
            profile = kyc_checks.Profile(
                full_name=customer.full_name if customer else "",
                date_of_birth=customer.date_of_birth if customer else None,
            )
            others = [
                kyc_checks.OtherSubmission(
                    same_user=o.user_id == sub.user_id,
                    sha256=o.sha256,
                    id_hash=o.id_number_hash,
                    rejected=o.review_decision == "REJECTED",
                )
                for o in db.scalars(select(KycSubmission).where(KycSubmission.id != sub.id))
            ]
            status, fields, findings, digest = kyc_checks.check_document(
                result.text, sub.doc_type, profile, sub.sha256, others, result.notes
            )
            sub.verification_status, sub.extracted, sub.findings = status, fields, findings
            sub.id_number_hash, sub.ocr_engine = digest, result.engine
            sub.ocr_text_masked = kyc_checks.mask_text(result.text)[:OCR_TEXT_LIMIT]
        except Exception as exc:  # noqa: BLE001 - never leave a submission stuck in PENDING
            logger.warning("kyc_check_failed", extra={"submission_id": sub.id, "error": type(exc).__name__})
            sub.verification_status = kyc_checks.REVIEW
            sub.findings = [
                {
                    "code": "CHECK_FAILED",
                    "severity": "review",
                    "message": "Automatic checks could not run; our team will review the document.",
                }
            ]
        sub.checked_at = kyc_checks.now()
        db.commit()
        # Only the status and finding codes are logged: no names, numbers or document text.
        logger.info(
            "kyc_checked",
            extra={
                "submission_id": sub.id,
                "status": sub.verification_status,
                "codes": [f["code"] for f in sub.findings or []],
            },
        )


@router.get("/me/kyc", response_model=KycStatus)
def my_kyc(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    subs = _submissions(db, user.id)
    latest = subs[-1] if subs else None
    can, reason = _can_submit(subs)
    return KycStatus(
        status=kyc_checks.overall_status(
            latest.verification_status if latest else None, latest and latest.review_decision
        ),
        can_submit=can,
        reason=reason,
        submissions=[_customer_out(s) for s in reversed(subs)],
    )


@router.post("/me/kyc", response_model=KycOut, status_code=201)
def submit_kyc(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: DocType = Form(...),
    consent: bool = Form(False),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    if user.is_admin:
        raise ApiError(403, "KYC is for customer accounts")
    if not consent:
        raise ApiError(400, "Please confirm your consent to identity verification", "CONSENT_REQUIRED")
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    if not customer or not customer.full_name or not customer.date_of_birth:
        raise ApiError(409, "Add your full name and date of birth to your profile first", "PROFILE_INCOMPLETE")
    subs = _submissions(db, user.id)
    can, reason = _can_submit(subs)
    if not can:
        raise ApiError(409, reason, "LIMIT_REACHED" if len(subs) >= MAX_SUBMISSIONS else "INVALID_STATE")

    validated = validate_upload(file.file.read(MAX_FILE_BYTES + 1), file.filename)
    digest = hashlib.sha256(validated.data).hexdigest()
    key = save_file(f"kyc/{user.id}/{secrets.token_hex(16)}.{validated.kind}", validated.data)
    sub = KycSubmission(
        user_id=user.id,
        doc_type=doc_type,
        filename=f"{doc_type.lower()}.{validated.kind}",  # never the uploaded name: it may hold a name or ID number
        content_type=validated.content_type,
        size_bytes=len(validated.data),
        sha256=digest,
        storage_key=key,
        consent_at=kyc_checks.now(),
        verification_status=kyc_checks.PENDING,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    background.add_task(process_submission, sub.id)
    logger.info("kyc_submitted", extra={"submission_id": sub.id, "doc_type": doc_type})
    return _customer_out(sub)


def _submission_for(db: Session, submission_id: int, user: CurrentUser) -> KycSubmission:
    sub = db.get(KycSubmission, submission_id)
    if not sub or (sub.user_id != user.id and not user.is_admin):
        raise ApiError(404, "KYC submission not found")
    return sub


@router.get("/kyc/{submission_id}/file")
def download_kyc_file(
    submission_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    sub = _submission_for(db, submission_id, user)
    if sub.storage_key == PURGED:
        raise ApiError(410, "This document was deleted under the retention policy", "DOCUMENT_DELETED")
    if user.is_admin:
        logger.info("kyc_file_downloaded", extra={"submission_id": sub.id, "admin_id": user.id})
    return Response(
        content=load_file(sub.storage_key),
        media_type=sub.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{sub.filename}"',  # never rendered inline
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/kyc", response_model=list[AdminKycOut])
def list_kyc(
    status: Literal["PENDING", "CHECKS_PASSED", "MANUAL_REVIEW", "FLAGGED", "OPEN", "VERIFIED", "REJECTED"]
    | None = Query(None),
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    query = select(KycSubmission).order_by(KycSubmission.id.desc())
    if status in ("VERIFIED", "REJECTED"):
        query = query.where(KycSubmission.review_decision == status)
    elif status == "OPEN":
        query = query.where(KycSubmission.review_decision.is_(None))
    elif status:
        query = query.where(KycSubmission.verification_status == status, KycSubmission.review_decision.is_(None))
    return [_admin_out(db, s) for s in db.scalars(query.limit(200))]


@router.get("/kyc/{submission_id}", response_model=AdminKycOut)
def get_kyc(submission_id: int, admin: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    sub = _submission_for(db, submission_id, admin)
    logger.info("kyc_viewed", extra={"submission_id": sub.id, "admin_id": admin.id})  # audit trail
    return _admin_out(db, sub, preview=True)


@router.post("/kyc/retention/run")
def run_retention(admin: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    purged = purge_expired(db)
    logger.info("kyc_retention_run", extra={"admin_id": admin.id, "count": purged})
    return {"purged": purged, "retention_days": retention_days()}


@router.post("/kyc/{submission_id}/review", response_model=AdminKycOut)
def review_kyc(
    submission_id: int,
    body: KycReview,
    request: Request,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    sub = _submission_for(db, submission_id, admin)
    if sub.review_decision:
        raise ApiError(409, f"This submission was already {sub.review_decision.lower()}", "INVALID_STATE")
    if sub.verification_status == kyc_checks.PENDING:
        raise ApiError(409, "Wait for the automatic checks to finish", "INVALID_STATE")
    if body.decision == "REJECTED" and not body.note:
        raise ApiError(400, "A note for the customer is required when rejecting KYC")
    sub.review_decision, sub.review_note = body.decision, body.note
    sub.reviewed_by, sub.reviewed_at = admin.id, kyc_checks.now()
    db.commit()
    db.refresh(sub)
    if body.decision == "VERIFIED":
        notify(
            sub.user_id,
            "KYC_VERIFIED",
            "KYC verified (simulated)",
            "Your demo KYC check is complete. This is a simulated check, not an official identity verification.",
            f"KYC-{sub.id}",
            request.state.request_id,
        )
    else:
        notify(
            sub.user_id,
            "KYC_REJECTED",
            "KYC not accepted",
            f"Your document was not accepted: {body.note}",
            f"KYC-{sub.id}",
            request.state.request_id,
        )
    logger.info("kyc_reviewed", extra={"submission_id": sub.id, "decision": body.decision, "admin_id": admin.id})
    return _admin_out(db, sub, preview=True)


@router.post("/kyc/{submission_id}/recheck", response_model=AdminKycOut)
def recheck_kyc(
    submission_id: int,
    background: BackgroundTasks,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    sub = _submission_for(db, submission_id, admin)
    if sub.review_decision:
        raise ApiError(409, "Decided submissions can't be re-checked", "INVALID_STATE")
    if sub.storage_key == PURGED:
        raise ApiError(410, "This document was deleted under the retention policy", "DOCUMENT_DELETED")
    sub.verification_status = kyc_checks.PENDING
    db.commit()
    db.refresh(sub)
    background.add_task(process_submission, sub.id)
    return _admin_out(db, sub)


@internal.get("/{user_id}/kyc")
def internal_kyc_status(user_id: int, db: Session = Depends(database.session)):
    """For other services (e.g. future high-value purchase or claim rules): status only, no document data."""
    subs = _submissions(db, user_id)
    latest = subs[-1] if subs else None
    return {
        "user_id": user_id,
        "status": kyc_checks.overall_status(
            latest.verification_status if latest else None, latest and latest.review_decision
        ),
    }


@internal.get("/{user_id}/kyc-signals")
def internal_kyc_signals(user_id: int, db: Session = Depends(database.session)):
    """Identity inputs for the claims fraud scorer: status and counts only.

    Never says which other accounts share a document or ID number (only how many), and returns no document data,
    names, numbers or hashes.
    """
    return _kyc_signals(db, user_id)


def _kyc_signals(db: Session, user_id: int) -> dict:
    subs = _submissions(db, user_id)
    latest = subs[-1] if subs else None
    hashes = {s.id_number_hash for s in subs if s.id_number_hash}
    files = {s.sha256 for s in subs}

    def other_accounts(column, values) -> int:
        if not values:
            return 0
        rows = db.scalars(
            select(KycSubmission.user_id)
            .where(column.in_(values), KycSubmission.user_id != user_id)
            .where((KycSubmission.review_decision.is_(None)) | (KycSubmission.review_decision != "REJECTED"))
            .distinct()
        )
        return len(list(rows))

    status = kyc_checks.overall_status(
        latest.verification_status if latest else None, latest and latest.review_decision
    )
    return {
        "user_id": user_id,
        "status": status,
        "verified": status == "VERIFIED",
        "submissions": len(subs),
        "rejected": sum(1 for s in subs if s.review_decision == "REJECTED"),
        "id_shared_with_accounts": other_accounts(KycSubmission.id_number_hash, hashes),
        "file_shared_with_accounts": other_accounts(KycSubmission.sha256, files),
        "latest_finding_codes": sorted({f.get("code") for f in (latest.findings or [])} if latest else set()),
    }


# Fields an advisory agent may see from the automatic checks. Names, dates of birth and the (masked) ID number stay
# out: the findings already say whether they matched the profile.
AGENT_FIELDS = ("expiry_date", "other_id_types")


@internal.get("/kyc/{submission_id}/summary")
def internal_kyc_summary(submission_id: int, db: Session = Depends(database.session)):
    """Read-only summary of one submission for the agent-service: status, review state and finding codes.

    Reuses the stored results of kyc_checks.check_document (never re-runs them). No file, OCR text, name, date of
    birth or ID number, masked or not, and no detail that says which other account shares a document."""
    sub = db.get(KycSubmission, submission_id)
    if sub is None:
        raise ApiError(404, "KYC submission not found")
    return _kyc_summary(db, sub)


def _kyc_summary(db: Session, sub: KycSubmission) -> dict:
    extracted = sub.extracted or {}
    subs = _submissions(db, sub.user_id)
    return {
        "id": sub.id,
        "user_id": sub.user_id,
        "doc_type": sub.doc_type,
        "verification_status": sub.verification_status,
        "review_decision": sub.review_decision,
        "checked_at": sub.checked_at.isoformat() if sub.checked_at else None,
        "created_at": sub.created_at.isoformat(),
        "file_available": sub.storage_key != PURGED,
        "fields_found": {
            "name": bool(extracted.get("name")),
            "date_of_birth": bool(extracted.get("date_of_birth") or extracted.get("year_of_birth")),
            "id_number": bool(extracted.get("id_number_masked")),
        },
        "fields": {k: extracted.get(k) for k in AGENT_FIELDS},
        "findings": [
            {
                "code": f.get("code"),
                "severity": f.get("severity"),
                "message": f.get("admin_message") or f.get("message"),
            }
            for f in (sub.findings or [])
        ],
        "customer_history": {
            "submissions": len(subs),
            "rejected": sum(1 for s in subs if s.review_decision == "REJECTED"),
            "is_latest": bool(subs) and subs[-1].id == sub.id,
        },
        "overall_status": kyc_checks.overall_status(
            subs[-1].verification_status if subs else None, subs[-1].review_decision if subs else None
        ),
    }


@internal.get("/kyc/{submission_id}/assessment")
def internal_kyc_assessment(submission_id: int, db: Session = Depends(database.session)):
    """Deterministic, advisory assessment of one submission for the KYC agent (kyc_assessment.assess).

    Built from the stored check results and duplicate counts only: no file, OCR text, name, date of birth or ID number,
    masked or not, and nothing that identifies another account. Read-only; the decision stays on the review endpoint.
    """
    sub = db.get(KycSubmission, submission_id)
    if sub is None:
        raise ApiError(404, "KYC submission not found")
    summary = _kyc_summary(db, sub)
    result = kyc_assessment.assess(summary, _kyc_signals(db, sub.user_id))
    return {**result, "user_id": sub.user_id, "overall_status": summary["overall_status"]}
