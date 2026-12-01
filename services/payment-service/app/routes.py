import logging
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin

from . import clients
from .cards import check_card
from .database import database
from .models import Payment

logger = logging.getLogger("payment")
router = APIRouter(prefix="/payments", tags=["payments"])


class PaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: int = Field(gt=0)
    card_number: str = Field(min_length=12, max_length=23, pattern=r"^[\d -]+$")
    card_expiry: str = Field(pattern=r"^(0[1-9]|1[0-2])/\d{2}$")
    card_cvv: str = Field(pattern=r"^\d{3,4}$")
    card_holder: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z][A-Za-z .'-]+$")

    def __repr__(self) -> str:  # never let card data reach logs via repr
        return f"PaymentRequest(policy_id={self.policy_id})"


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    transaction_ref: str
    user_id: int
    policy_id: int
    policy_number: str
    amount: float
    currency: str
    status: str
    activation_status: str
    card_brand: str
    card_last4: str
    failure_reason: str | None
    created_at: datetime


def _try_activate(db: Session, payment: Payment, request_id: str | None) -> Payment:
    """Activate the policy for a successful payment. Failure leaves PENDING_ACTIVATION (no re-charge)."""
    if payment.status != "SUCCESS" or payment.activation_status == "ACTIVATED":
        return payment
    try:
        clients.activate_policy(payment.policy_id, payment.id, request_id)
        payment.activation_status = "ACTIVATED"
    except ApiError as exc:
        logger.warning("policy_activation_failed", extra={"payment_id": payment.id, "status": exc.status_code})
        payment.activation_status = "PENDING_ACTIVATION"
    db.commit()
    db.refresh(payment)
    return payment


def _successful_payment(db: Session, policy_id: int) -> Payment | None:
    return db.scalar(select(Payment).where(Payment.policy_id == policy_id, Payment.status == "SUCCESS"))


@router.post("", response_model=PaymentOut, status_code=201)
def make_payment(
    body: PaymentRequest,
    request: Request,
    response: Response,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    rid = request.state.request_id

    # 1) Request-level idempotency: replay returns the original result.
    previous = db.scalar(select(Payment).where(Payment.idempotency_key == idempotency_key))
    if previous:
        if previous.user_id != user.id or previous.policy_id != body.policy_id:
            raise ApiError(409, "Idempotency-Key was already used for a different request", "IDEMPOTENCY_CONFLICT")
        response.status_code = 200
        return _try_activate(db, previous, rid)

    # 2) Amount and ownership always come from policy-service, never from the client.
    policy = clients.get_policy(body.policy_id, rid)
    if policy["user_id"] != user.id:
        raise ApiError(404, "Policy not found")

    # 3) Policy-level idempotency: never charge twice for one policy.
    paid = _successful_payment(db, body.policy_id)
    if paid:
        if paid.activation_status == "PENDING_ACTIVATION":
            response.status_code = 200
            return _try_activate(db, paid, rid)
        raise ApiError(409, "This policy has already been paid", "ALREADY_PAID")
    if policy["status"] != "PENDING_PAYMENT":
        raise ApiError(409, f"Policy is {policy['status']} and cannot be paid", "INVALID_STATE")

    brand, approved, last4 = check_card(body.card_number, body.card_expiry)
    payment = Payment(
        transaction_ref=f"TXN-{secrets.token_hex(6).upper()}",
        idempotency_key=idempotency_key,
        user_id=user.id,
        policy_id=body.policy_id,
        policy_number=policy["policy_number"],
        amount=policy["premium_amount"],
        status="SUCCESS" if approved else "FAILED",
        activation_status="PENDING_ACTIVATION" if approved else "NOT_APPLICABLE",
        card_brand=brand,
        card_last4=last4,
        failure_reason=None if approved else "Card declined by issuer (simulated)",
    )
    db.add(payment)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request with the same key or for the same policy won the race.
        db.rollback()
        winner = db.scalar(select(Payment).where(Payment.idempotency_key == idempotency_key))
        if winner and winner.user_id == user.id and winner.policy_id == body.policy_id:
            response.status_code = 200
            return winner
        raise ApiError(409, "This policy has already been paid", "ALREADY_PAID") from None
    db.refresh(payment)

    if not approved:
        clients.notify(
            user.id,
            "PAYMENT_FAILED",
            "Payment declined",
            f"Your payment for {payment.policy_number} was declined. Please try another card.",
            payment.transaction_ref,
            request_id=rid,
        )
        logger.info("payment_declined", extra={"payment_id": payment.id})
        raise ApiError(402, "Payment was declined (simulated). Try another test card.", "PAYMENT_DECLINED")

    logger.info("payment_succeeded", extra={"payment_id": payment.id, "policy_id": payment.policy_id})
    clients.notify(
        user.id,
        "PAYMENT_SUCCESS",
        "Payment received",
        f"We received ₹{payment.amount:,.2f} for {payment.policy_number} (ref {payment.transaction_ref}).",
        payment.transaction_ref,
        request_id=rid,
    )
    return _try_activate(db, payment, rid)


@router.get("", response_model=list[PaymentOut])
def list_payments(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    return db.scalars(select(Payment).where(Payment.user_id == user.id).order_by(Payment.id.desc())).all()


@router.get("/admin/all", response_model=list[PaymentOut])
def admin_list(_: CurrentUser = Depends(require_admin), db: Session = Depends(database.session)):
    return db.scalars(select(Payment).order_by(Payment.id.desc())).all()


@router.get("/{payment_id}", response_model=PaymentOut)
def get_payment(
    payment_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)
):
    payment = db.get(Payment, payment_id)
    if not payment or (payment.user_id != user.id and not user.is_admin):
        raise ApiError(404, "Payment not found")
    return payment


@router.post("/{payment_id}/retry-activation", response_model=PaymentOut)
def retry_activation(
    payment_id: int,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    payment = db.get(Payment, payment_id)
    if not payment or (payment.user_id != user.id and not user.is_admin):
        raise ApiError(404, "Payment not found")
    if payment.status != "SUCCESS":
        raise ApiError(409, "Only successful payments can activate a policy", "INVALID_STATE")
    return _try_activate(db, payment, request.state.request_id)
