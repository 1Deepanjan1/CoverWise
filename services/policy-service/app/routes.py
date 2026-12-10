import logging
import secrets
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin, require_internal

from . import clients
from .database import database
from .models import Policy
from .schemas import ActivateRequest, PolicyCreate, PolicyOut

logger = logging.getLogger("policy")
router = APIRouter(prefix="/policies", tags=["policies"])
internal = APIRouter(prefix="/internal/policies", tags=["internal"], dependencies=[Depends(require_internal)])

CATEGORY_CODES = {"health": "HLT", "life": "LIF", "motor": "MOT", "travel": "TRV"}


def _policy_number(category: str) -> str:
    return f"CW-{CATEGORY_CODES.get(category, 'GEN')}-{date.today().year}-{secrets.token_hex(3).upper()}"


def _number_taken(db: Session, number: str) -> bool:
    """Whether a policy already has this number (diagnostics only; never raises)."""
    try:
        return db.scalar(select(Policy.id).where(Policy.policy_number == number)) is not None
    except Exception:  # noqa: BLE001 - a log field must not turn a 409 into a 500
        return False


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def _refresh_expiry(db: Session, policies: list[Policy]) -> None:
    today = date.today()
    changed = False
    for p in policies:
        if p.status == "ACTIVE" and p.end_date and p.end_date < today:
            p.status = "EXPIRED"
            changed = True
    if changed:
        db.commit()


def _owned(db: Session, policy_id: int, user: CurrentUser) -> Policy:
    policy = db.get(Policy, policy_id)
    if not policy or (policy.user_id != user.id and not user.is_admin):
        raise ApiError(404, "Policy not found")
    _refresh_expiry(db, [policy])
    return policy


@router.post("", response_model=PolicyOut, status_code=201)
def create_policy(
    body: PolicyCreate,
    request: Request,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    existing = db.scalar(select(Policy).where(Policy.quote_id == body.quote_id))
    if existing:
        if existing.user_id != user.id:
            raise ApiError(404, "Quote not found")
        response.status_code = 200  # idempotent: same quote returns the same policy
        return existing

    rid = request.state.request_id
    quote = clients.get_quote(body.quote_id, rid)
    if quote["user_id"] != user.id:
        raise ApiError(404, "Quote not found")
    if quote["status"] != "ACTIVE":
        raise ApiError(409, "This quote has already been used", "INVALID_STATE")
    if quote["is_expired"]:
        raise ApiError(400, "This quote has expired; please generate a new quote")

    policy = Policy(
        policy_number=_policy_number(quote["category"]),
        user_id=user.id,
        quote_id=quote["id"],
        plan_id=quote["plan_id"],
        plan_name=quote["plan_name"],
        provider_name=quote["provider_name"],
        category=quote["category"],
        insured_name=body.insured_name.strip(),
        nominee_name=body.nominee_name.strip() if body.nominee_name else None,
        sum_insured=quote["sum_insured"],
        premium_amount=quote["total_premium"],
        term_years=quote["term_years"],
        coverage_days=quote["inputs"].get("trip_days") if quote["category"] == "travel" else None,
        status="PENDING_PAYMENT",
    )
    number = policy.policy_number
    db.add(policy)
    try:
        db.commit()
    except IntegrityError:
        # Concurrent request for the same quote won the race: return that policy.
        db.rollback()
        existing = db.scalar(select(Policy).where(Policy.quote_id == body.quote_id))
        if existing and existing.user_id == user.id:
            response.status_code = 200
            return existing
        # Not this customer's policy for the quote: record which unique column clashed (evidence for CI run 9).
        logger.warning(
            "policy_create_conflict",
            extra={"quote_policy_exists": existing is not None, "policy_number_taken": _number_taken(db, number)},
        )
        raise ApiError(409, "A policy for this quote already exists", "CONFLICT") from None
    db.refresh(policy)
    clients.mark_quote_used(quote["id"], rid)
    clients.notify(
        user.id,
        "POLICY_CREATED",
        "Policy created — payment pending",
        f"{policy.plan_name} ({policy.policy_number}) is reserved. Complete payment to activate it.",
        policy.policy_number,
        request_id=rid,
    )
    logger.info("policy_created", extra={"policy_id": policy.id, "user_id": user.id})
    return policy


@router.get("", response_model=list[PolicyOut])
def list_policies(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    policies = list(db.scalars(select(Policy).where(Policy.user_id == user.id).order_by(Policy.id.desc())))
    _refresh_expiry(db, policies)
    return policies


@router.get("/admin/all", response_model=list[PolicyOut])
def admin_list(_: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    policies = list(db.scalars(select(Policy).order_by(Policy.id.desc())))
    _refresh_expiry(db, policies)
    return policies


@router.get("/{policy_id}", response_model=PolicyOut)
def get_policy(policy_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    return _owned(db, policy_id, user)


@router.post("/{policy_id}/cancel", response_model=PolicyOut)
def cancel_policy(
    policy_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    policy = _owned(db, policy_id, user)
    if policy.status != "PENDING_PAYMENT":
        raise ApiError(409, "Only policies awaiting payment can be cancelled", "INVALID_STATE")
    policy.status = "CANCELLED"
    db.commit()
    return policy


@router.post("/{policy_id}/renew", response_model=PolicyOut, status_code=201)
def renew_policy(
    policy_id: int,
    request: Request,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    original = _owned(db, policy_id, user)
    if original.user_id != user.id:
        raise ApiError(404, "Policy not found")
    if original.status not in ("ACTIVE", "EXPIRED"):
        raise ApiError(409, "Only active or expired policies can be renewed", "INVALID_STATE")
    pending = db.scalar(
        select(Policy).where(Policy.renewal_of == original.id, Policy.status.in_(["PENDING_PAYMENT", "ACTIVE"]))
    )
    if pending:
        if pending.status == "PENDING_PAYMENT":
            response.status_code = 200
            return pending
        raise ApiError(409, "This policy has already been renewed", "CONFLICT")
    renewal = Policy(
        policy_number=_policy_number(original.category),
        user_id=user.id,
        quote_id=None,
        plan_id=original.plan_id,
        plan_name=original.plan_name,
        provider_name=original.provider_name,
        category=original.category,
        insured_name=original.insured_name,
        nominee_name=original.nominee_name,
        sum_insured=original.sum_insured,
        premium_amount=original.premium_amount,
        term_years=original.term_years,
        coverage_days=original.coverage_days,
        renewal_of=original.id,
    )
    db.add(renewal)
    db.commit()
    db.refresh(renewal)
    clients.notify(
        user.id,
        "POLICY_RENEWAL",
        "Renewal created",
        f"Renewal {renewal.policy_number} is awaiting payment.",
        renewal.policy_number,
        request_id=request.state.request_id,
    )
    return renewal


# ---- internal (payment-service, claims-service) ----


@internal.get("/{policy_id}", response_model=PolicyOut)
def internal_get(policy_id: int, db: Session = Depends(database.session)):
    policy = db.get(Policy, policy_id)
    if not policy:
        raise ApiError(404, "Policy not found")
    _refresh_expiry(db, [policy])
    return policy


@internal.post("/{policy_id}/activate", response_model=PolicyOut)
def internal_activate(policy_id: int, body: ActivateRequest, request: Request, db: Session = Depends(database.session)):
    policy = db.get(Policy, policy_id)
    if not policy:
        raise ApiError(404, "Policy not found")
    if policy.status == "ACTIVE":
        return policy  # idempotent: safe to call again after a retry
    if policy.status != "PENDING_PAYMENT":
        raise ApiError(409, f"Policy cannot be activated from status {policy.status}", "INVALID_STATE")

    start = date.today()
    if policy.renewal_of:
        previous = db.get(Policy, policy.renewal_of)
        if previous and previous.end_date and previous.end_date >= start:
            start = previous.end_date + timedelta(days=1)
    if policy.coverage_days:
        end = start + timedelta(days=policy.coverage_days - 1)
    else:
        end = _add_years(start, policy.term_years) - timedelta(days=1)

    policy.status = "ACTIVE"
    policy.start_date = start
    policy.end_date = end
    policy.payment_id = body.payment_id
    policy.activated_at = datetime.now(UTC)
    db.commit()
    db.refresh(policy)
    clients.notify(
        policy.user_id,
        "POLICY_ACTIVATED",
        "Your policy is active",
        f"{policy.plan_name} ({policy.policy_number}) is active from {start:%d %b %Y} to {end:%d %b %Y}.",
        policy.policy_number,
        request_id=request.state.request_id,
    )
    logger.info("policy_activated", extra={"policy_id": policy.id})
    return policy
