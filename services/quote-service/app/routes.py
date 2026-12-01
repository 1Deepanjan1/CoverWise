import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_internal

from . import clients
from .database import database
from .logic import calculate_premium, compare_highlights
from .models import Quote

router = APIRouter(prefix="/quotes", tags=["quotes"])
internal = APIRouter(prefix="/internal/quotes", tags=["internal"], dependencies=[Depends(require_internal)])

QUOTE_VALIDITY = timedelta(days=7)


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: int = Field(gt=0)
    age: int = Field(ge=18, le=80)
    sum_insured: float | None = Field(default=None, gt=0)
    term_years: int | None = Field(default=None, ge=1, le=40)
    smoker: bool = False
    members: int | None = Field(default=None, ge=1, le=6)
    vehicle_age: int | None = Field(default=None, ge=0, le=15)
    trip_days: int | None = Field(default=None, ge=1, le=180)


class QuoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    quote_number: str
    user_id: int
    plan_id: int
    plan_name: str
    provider_name: str
    category: str
    inputs: dict
    sum_insured: float
    term_years: int
    annual_premium: float
    tax_amount: float
    total_premium: float
    breakdown: list[dict]
    status: str
    valid_until: datetime
    created_at: datetime


def _aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; treat them as UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@router.get("/compare")
def compare(plan_ids: str = Query(min_length=1, max_length=50, pattern=r"^\d+(,\d+)*$"), request: Request = None):
    ids = list(dict.fromkeys(int(x) for x in plan_ids.split(",")))
    if not 2 <= len(ids) <= 3:
        raise ApiError(400, "Select 2 or 3 plans to compare")
    plans = [clients.get_plan(pid, request.state.request_id) for pid in ids]
    if len({p["category"]["slug"] for p in plans}) > 1:
        raise ApiError(400, "Plans must be from the same category to compare")
    return {"plans": plans, "highlights": compare_highlights(plans)}


@router.post("", response_model=QuoteOut, status_code=201)
def create_quote(
    body: QuoteRequest,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    plan = clients.get_plan(body.plan_id, request.state.request_id)
    if not plan.get("is_active", True):
        raise ApiError(400, "This plan is no longer available")
    inputs = body.model_dump(exclude={"plan_id"}, exclude_none=True)
    result = calculate_premium(plan, inputs)
    quote = Quote(
        quote_number=f"QT-{datetime.now(UTC):%y%m%d}-{secrets.token_hex(3).upper()}",
        user_id=user.id,
        plan_id=plan["id"],
        plan_name=plan["name"],
        provider_name=plan["provider"]["name"],
        category=plan["category"]["slug"],
        inputs=inputs,
        valid_until=datetime.now(UTC) + QUOTE_VALIDITY,
        **result,
    )
    db.add(quote)
    db.commit()
    db.refresh(quote)
    return quote


@router.get("", response_model=list[QuoteOut])
def list_quotes(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    return db.scalars(select(Quote).where(Quote.user_id == user.id).order_by(Quote.id.desc())).all()


@router.get("/{quote_id}", response_model=QuoteOut)
def get_quote(quote_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    quote = db.get(Quote, quote_id)
    if not quote or (quote.user_id != user.id and not user.is_admin):
        raise ApiError(404, "Quote not found")
    return quote


@internal.get("/{quote_id}")
def internal_get(quote_id: int, db: Session = Depends(database.session)):
    quote = db.get(Quote, quote_id)
    if not quote:
        raise ApiError(404, "Quote not found")
    data = QuoteOut.model_validate(quote).model_dump(mode="json")
    data["is_expired"] = _aware(quote.valid_until) < datetime.now(UTC)
    return data


@internal.post("/{quote_id}/mark-used")
def internal_mark_used(quote_id: int, db: Session = Depends(database.session)):
    quote = db.get(Quote, quote_id)
    if not quote:
        raise ApiError(404, "Quote not found")
    quote.status = "USED"
    db.commit()
    return {"id": quote.id, "status": quote.status}
