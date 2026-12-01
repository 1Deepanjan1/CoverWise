import logging
import secrets
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin
from coverwise_common.text import clean_text

from . import clients
from .database import database
from .models import Claim, ClaimEvent

logger = logging.getLogger("claims")
router = APIRouter(prefix="/claims", tags=["claims"])

ClaimType = Literal[
    "hospitalization", "accident", "theft", "death", "trip_cancellation", "baggage_loss", "medical", "other"
]
OPEN_STATUSES = ("SUBMITTED", "UNDER_REVIEW")


class ClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: int = Field(gt=0)
    claim_type: ClaimType
    incident_date: date
    amount_claimed: float = Field(gt=0, le=100_000_000)
    description: str = Field(min_length=10, max_length=2000)

    @field_validator("description")
    @classmethod
    def sanitize(cls, v: str) -> str:
        v = clean_text(v)
        if len(v) < 10:
            raise ValueError("Description must be at least 10 characters")
        return v


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start_review", "approve", "reject"]
    amount_approved: float | None = Field(default=None, gt=0)
    remarks: str | None = Field(default=None, max_length=1000)

    @field_validator("remarks")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    note: str
    actor_role: str
    created_at: datetime


class ClaimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_number: str
    user_id: int
    policy_id: int
    policy_number: str
    plan_name: str
    category: str
    claim_type: str
    incident_date: date
    amount_claimed: float
    amount_approved: float | None
    description: str
    status: str
    admin_remarks: str | None
    created_at: datetime
    updated_at: datetime
    events: list[EventOut]


@router.post("", response_model=ClaimOut, status_code=201)
def submit_claim(
    body: ClaimCreate,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    rid = request.state.request_id
    policy = clients.get_policy(body.policy_id, rid)
    if policy["user_id"] != user.id:
        raise ApiError(404, "Policy not found")
    if policy["status"] != "ACTIVE":
        raise ApiError(400, "Claims can only be filed against an active policy")
    if body.incident_date > date.today():
        raise ApiError(400, "Incident date cannot be in the future")
    start = date.fromisoformat(policy["start_date"])
    end = date.fromisoformat(policy["end_date"])
    if not start <= body.incident_date <= end:
        raise ApiError(400, f"Incident date must be within the policy period ({start} to {end})")
    if body.amount_claimed > policy["sum_insured"]:
        raise ApiError(400, f"Claim amount cannot exceed the sum insured (₹{policy['sum_insured']:,.0f})")
    duplicate = db.scalar(
        select(Claim).where(
            Claim.policy_id == body.policy_id,
            Claim.incident_date == body.incident_date,
            Claim.claim_type == body.claim_type,
            Claim.status.in_(OPEN_STATUSES),
        )
    )
    if duplicate:
        raise ApiError(409, f"An open claim ({duplicate.claim_number}) already exists for this incident", "CONFLICT")

    claim = Claim(
        claim_number=f"CLM-{date.today():%y%m}-{secrets.token_hex(3).upper()}",
        user_id=user.id,
        policy_id=policy["id"],
        policy_number=policy["policy_number"],
        plan_name=policy["plan_name"],
        category=policy["category"],
        claim_type=body.claim_type,
        incident_date=body.incident_date,
        amount_claimed=body.amount_claimed,
        description=body.description,
    )
    claim.events.append(ClaimEvent(status="SUBMITTED", note="Claim submitted by customer", actor_role="customer"))
    db.add(claim)
    db.commit()
    db.refresh(claim)
    clients.notify(
        user.id,
        "CLAIM_SUBMITTED",
        "Claim submitted",
        f"Claim {claim.claim_number} for ₹{claim.amount_claimed:,.2f} has been received.",
        claim.claim_number,
        request_id=rid,
    )
    logger.info("claim_submitted", extra={"claim_id": claim.id})
    return claim


@router.get("", response_model=list[ClaimOut])
def list_claims(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    return db.scalars(select(Claim).where(Claim.user_id == user.id).order_by(Claim.id.desc())).all()


@router.get("/admin/all", response_model=list[ClaimOut])
def admin_list(
    status: Literal["SUBMITTED", "UNDER_REVIEW", "APPROVED", "REJECTED"] | None = Query(default=None),
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    stmt = select(Claim).order_by(Claim.id.desc())
    if status:
        stmt = stmt.where(Claim.status == status)
    return db.scalars(stmt).all()


@router.get("/{claim_id}", response_model=ClaimOut)
def get_claim(claim_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    claim = db.get(Claim, claim_id)
    if not claim or (claim.user_id != user.id and not user.is_admin):
        raise ApiError(404, "Claim not found")
    return claim


TRANSITIONS = {
    "start_review": ({"SUBMITTED"}, "UNDER_REVIEW"),
    "approve": ({"UNDER_REVIEW"}, "APPROVED"),
    "reject": ({"SUBMITTED", "UNDER_REVIEW"}, "REJECTED"),
}


@router.post("/{claim_id}/review", response_model=ClaimOut)
def review_claim(
    claim_id: int,
    body: ReviewRequest,
    request: Request,
    _: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    claim = db.get(Claim, claim_id)
    if not claim:
        raise ApiError(404, "Claim not found")
    allowed_from, new_status = TRANSITIONS[body.action]
    if claim.status not in allowed_from:
        raise ApiError(409, f"Cannot {body.action.replace('_', ' ')} a claim that is {claim.status}", "INVALID_STATE")

    if body.action == "approve":
        if body.amount_approved is None:
            raise ApiError(400, "amount_approved is required to approve a claim")
        if body.amount_approved > claim.amount_claimed:
            raise ApiError(400, "Approved amount cannot exceed the claimed amount")
        claim.amount_approved = body.amount_approved
        note = f"Approved for ₹{body.amount_approved:,.2f}"
    elif body.action == "reject":
        if not body.remarks:
            raise ApiError(400, "Remarks are required to reject a claim")
        note = "Claim rejected"
    else:
        note = "Claim is under review by our claims team"

    claim.status = new_status
    if body.remarks:
        claim.admin_remarks = body.remarks
        note = f"{note}: {body.remarks}"
    claim.events.append(ClaimEvent(status=new_status, note=note[:500], actor_role="admin"))
    db.commit()
    db.refresh(claim)
    clients.notify(
        claim.user_id,
        f"CLAIM_{new_status}",
        f"Claim {new_status.replace('_', ' ').lower()}",
        f"Claim {claim.claim_number}: {note}",
        claim.claim_number,
        request_id=request.state.request_id,
    )
    logger.info("claim_reviewed", extra={"claim_id": claim.id, "status": new_status})
    return claim
