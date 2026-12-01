from datetime import UTC, date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from coverwise_common.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    policy_number: Mapped[str] = mapped_column(String(30), unique=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    # UNIQUE: one quote can never produce two policies (NULL allowed for renewals).
    quote_id: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    plan_id: Mapped[int] = mapped_column(Integer)
    plan_name: Mapped[str] = mapped_column(String(120))
    provider_name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(30))
    insured_name: Mapped[str] = mapped_column(String(100))
    nominee_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sum_insured: Mapped[float] = mapped_column(Float)
    premium_amount: Mapped[float] = mapped_column(Float)
    term_years: Mapped[int] = mapped_column(Integer)
    coverage_days: Mapped[int | None] = mapped_column(Integer, nullable=True)  # travel trips
    status: Mapped[str] = mapped_column(String(20), default="PENDING_PAYMENT", index=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    renewal_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
