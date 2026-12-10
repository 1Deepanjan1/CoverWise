"""Read-only internal API for other services (agent-service). Not routed by the gateway; needs X-Internal-Token.

The fraud signals endpoint runs the deterministic, advisory scorer (fraud.py) over the same stored data, plus policy
dates and amounts and the customer's KYC counts. Read-only: it never changes a claim.

The review bundle is what an advisory agent needs to prepare a claim assessment: the claim, its timeline, the
automatic document findings and the claim-level summary. It reuses the existing checks (verification.py) and
never re-runs them. Data minimisation: no names from documents, no OCR text, no file contents or storage keys;
the customer's free-text description is PII-masked, shortened and marked as untrusted text.

The assessment endpoint runs the deterministic, advisory claim assessment (claim_assessment.py) over the same stored
data plus the policy record and the plan's published terms. Read-only: it never changes a claim. Its output carries
no names, no OCR text and not the description itself (only which exclusion concept it mentions).
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.pii import mask_pii
from coverwise_common.security import require_internal

from . import claim_assessment, clients, fraud, verification
from .database import database
from .models import Claim, ClaimDocument

internal = APIRouter(prefix="/internal/claims", tags=["internal"], dependencies=[Depends(require_internal)])

DESCRIPTION_LIMIT = 1_000
# Document fields an agent may see. "name" (patient / insured name) is deliberately left out.
DOCUMENT_FIELDS = ("invoice_number", "date", "amount", "provider")
# Finding messages that embed personal data (names read from the document and the insured person's name) are replaced
# with a neutral text: the code already says what was found.
NEUTRAL_MESSAGES = {"NAME_MISMATCH": "The name on the document does not match the insured person."}


def _finding(f: dict) -> dict:
    code = f.get("code")
    return {"code": code, "severity": f.get("severity"), "message": NEUTRAL_MESSAGES.get(code, f.get("message"))}


def _document(doc: ClaimDocument) -> dict:
    extracted = doc.extracted or {}
    return {
        "id": doc.id,
        "doc_type": doc.doc_type,
        "verification_status": doc.verification_status,
        "review_decision": doc.review_decision,
        "checked_at": doc.checked_at.isoformat() if doc.checked_at else None,
        "extracted": {k: extracted.get(k) for k in DOCUMENT_FIELDS},
        "findings": [_finding(f) for f in (doc.findings or [])],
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


def _optional(call, *args) -> dict | None:
    """Policy and KYC inputs are best effort: when a service is down, the scorer marks them unavailable."""
    try:
        return call(*args)
    except ApiError:
        return None


@internal.get("/{claim_id}/fraud-signals")
def fraud_signals(claim_id: int, request: Request, db: Session = Depends(database.session)):
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise ApiError(404, "Claim not found")
    docs = list(db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id).order_by(ClaimDocument.id)))
    documents = [{**_document(d), "sha256": d.sha256} for d in docs]
    # documents of other claims that could duplicate these (same file, or any extracted invoice number)
    rows = db.execute(
        select(
            ClaimDocument.id, ClaimDocument.user_id, ClaimDocument.sha256, ClaimDocument.extracted, Claim.claim_number
        )
        .join(Claim, Claim.id == ClaimDocument.claim_id)
        .where(ClaimDocument.claim_id != claim.id)
    ).all()
    others = [
        {
            "document_id": r.id,
            "claim_number": r.claim_number,
            "same_customer": r.user_id == claim.user_id,
            "sha256": r.sha256,
            "invoice_number": (r.extracted or {}).get("invoice_number"),
            "provider": (r.extracted or {}).get("provider"),
        }
        for r in rows
    ]
    prior = [
        {"claim_number": c.claim_number, "status": c.status, "created_at": c.created_at.isoformat()}
        for c in db.scalars(select(Claim).where(Claim.user_id == claim.user_id, Claim.id != claim.id))
    ]
    rid = request.headers.get("x-request-id")
    policy = _optional(clients.get_policy, claim.policy_id, rid)
    kyc = _optional(clients.get_kyc_signals, claim.user_id, rid)
    facts = {
        "id": claim.id,
        "claim_number": claim.claim_number,
        "incident_date": claim.incident_date,
        "amount_claimed": claim.amount_claimed,
        "created_at": claim.created_at,
    }
    policy_facts = (
        {k: policy.get(k) for k in ("policy_number", "start_date", "end_date", "sum_insured", "status")}
        if policy
        else None
    )
    result = fraud.assess(facts, documents, others, prior, policy_facts, kyc)
    result["claim_status"] = claim.status  # context only: the scorer never changes it
    return result


@internal.get("/{claim_id}/assessment")
def assessment(claim_id: int, request: Request, db: Session = Depends(database.session)):
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise ApiError(404, "Claim not found")
    docs = list(db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id).order_by(ClaimDocument.id)))
    documents = [_document(d) for d in docs]
    summary = {
        **verification.claim_summary(claim.amount_claimed, documents),
        # checked bills only: a bill still being checked is not "unreadable"
        "bill_documents": sum(
            1
            for d in documents
            if d["doc_type"] in claim_assessment.BILL_TYPES and d["verification_status"] != verification.PENDING
        ),
    }
    rid = request.headers.get("x-request-id")
    policy = _optional(clients.get_policy, claim.policy_id, rid)
    plan = _optional(clients.get_plan, policy["plan_id"], rid) if policy and policy.get("plan_id") else None
    description, _ = mask_pii((claim.description or "")[:DESCRIPTION_LIMIT])
    facts = {
        "id": claim.id,
        "claim_number": claim.claim_number,
        "policy_id": claim.policy_id,
        "category": claim.category,
        "claim_type": claim.claim_type,
        "status": claim.status,
        "incident_date": claim.incident_date,
        "created_at": claim.created_at,
        "amount_claimed": claim.amount_claimed,
        "description": description,  # matched against exclusion words only; never returned
    }
    policy_facts = (
        {k: policy.get(k) for k in ("policy_number", "status", "start_date", "end_date", "sum_insured", "plan_id")}
        if policy
        else None
    )
    plan_terms = {k: plan.get(k) for k in ("id", "exclusions", "features")} if plan else None
    return claim_assessment.assess(facts, documents, summary, policy_facts, plan_terms)
