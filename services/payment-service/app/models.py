from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from coverwise_common.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        # Policy-level idempotency: at most one successful payment per policy.
        Index(
            "uq_payments_one_success_per_policy",
            "policy_id",
            unique=True,
            sqlite_where=text("status = 'SUCCESS'"),
            postgresql_where=text("status = 'SUCCESS'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transaction_ref: Mapped[str] = mapped_column(String(40), unique=True)
    # Request-level idempotency: one row per Idempotency-Key.
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    policy_id: Mapped[int] = mapped_column(Integer, index=True)
    policy_number: Mapped[str] = mapped_column(String(30), default="")
    amount: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20))  # SUCCESS | FAILED
    activation_status: Mapped[str] = mapped_column(String(30))  # ACTIVATED | PENDING_ACTIVATION | NOT_APPLICABLE
    card_brand: Mapped[str] = mapped_column(String(20))
    card_last4: Mapped[str] = mapped_column(String(4))  # never the full number, never the CVV
    failure_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
