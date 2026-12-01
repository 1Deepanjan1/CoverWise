from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

NAME_PATTERN = r"^[A-Za-z][A-Za-z .'-]{1,99}$"


class PolicyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote_id: int = Field(gt=0)
    insured_name: str = Field(min_length=2, max_length=100, pattern=NAME_PATTERN)
    nominee_name: str | None = Field(default=None, min_length=2, max_length=100, pattern=NAME_PATTERN)


class ActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_id: int = Field(gt=0)


class PolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    policy_number: str
    user_id: int
    quote_id: int | None
    plan_id: int
    plan_name: str
    provider_name: str
    category: str
    insured_name: str
    nominee_name: str | None
    sum_insured: float
    premium_amount: float
    term_years: int
    coverage_days: int | None
    status: str
    start_date: date | None
    end_date: date | None
    renewal_of: int | None
    payment_id: int | None
    created_at: datetime
    activated_at: datetime | None
