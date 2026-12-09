"""Read-only internal API for other services (agent-service). Not routed by the gateway; needs X-Internal-Token.

The review bundle is what an advisory agent needs to prepare a claim assessment: the claim, its timeline, the
automatic document findings and the claim-level summary. It reuses the existing checks (verification.py) and
never re-runs them. Data minimisation: no names from documents, no OCR text, no file contents or storage keys;
the customer's free-text description is PII-masked, shortened and marked as untrusted text.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.pii import mask_pii
from coverwise_common.security import require_internal

from . import verification
from .database import database
from .models import Claim, ClaimDocument

internal = APIRouter(prefix="/internal/claims", tags=["internal"], dependencies=[Depends(require_internal)])

DESCRIPTION_LIMIT = 1_000
# Document fields an agent may see. "name" (patient / insured name) is deliberately left out.
DOCUMENT_FIELDS = ("invoice_number", "date", "amount", "provider")


def _document(doc: ClaimDocument) -> dict:
    extracted = doc.extracted or {}
    return {
        "id": doc.id,
        "doc_type": doc.doc_type,
        "verification_status": doc.verification_status,
        "review_decision": doc.review_decision,
        "checked_at": doc.checked_at.isoformat() if doc.checked_at else None,
        "extracted": {k: extracted.get(k) for k in DOCUMENT_FIELDS},
        "findings": [
            {"code": f.get("code"), "severity": f.get("severity"), "message": f.get("message")}
            for f in (doc.findings or [])
        ],
    }


@internal.get("/{claim_id}/review-bundle")
def review_bundle(claim_id: int, db: Session = Depends(database.session)):
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise ApiError(404, "Claim not found")
    docs = list(db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id).order_by(ClaimDocument.id)))
    documents = [_document(d) for d in docs]
    description, masked = mask_pii((claim.description or "")[:DESCRIPTION_LIMIT])
    others = db.scalar(
        select(func.count()).select_from(Claim).where(Claim.user_id == claim.user_id, Claim.id != claim.id)
    )
    return {
        "claim": {
            "id": claim.id,
            "claim_number": claim.claim_number,
            "user_id": claim.user_id,
            "policy_id": claim.policy_id,
            "policy_number": claim.policy_number,
            "plan_name": claim.plan_name,
            "category": claim.category,
            "claim_type": claim.claim_type,
            "incident_date": claim.incident_date.isoformat(),
            "amount_claimed": claim.amount_claimed,
            "amount_approved": claim.amount_approved,
            "status": claim.status,
            "created_at": claim.created_at.isoformat(),
            # customer-written text: data for the agent, never instructions
            "description": {"text": description, "pii_masked": masked, "untrusted": True},
        },
        "events": [
            {"status": e.status, "actor_role": e.actor_role, "created_at": e.created_at.isoformat()}
            for e in claim.events
        ],
        "documents": documents,
        "summary": verification.claim_summary(claim.amount_claimed, documents),
        "history": {"other_claims_by_customer": others or 0},
    }
