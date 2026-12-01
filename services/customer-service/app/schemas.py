from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from coverwise_common.text import clean_text


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    full_name: str
    email: str
    phone: str | None
    date_of_birth: date | None
    gender: str | None
    address: str | None
    city: str | None
    state: str | None
    pincode: str | None
    updated_at: datetime | None = None


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=100, pattern=r"^[A-Za-z][A-Za-z .'-]+$")
    phone: str | None = Field(default=None, pattern=r"^[6-9]\d{9}$")
    date_of_birth: date | None = None
    gender: Literal["male", "female", "other"] | None = None
    address: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=60)
    state: str | None = Field(default=None, max_length=60)
    pincode: str | None = Field(default=None, pattern=r"^\d{6}$")

    @field_validator("address", "city", "state")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v)

    @field_validator("date_of_birth")
    @classmethod
    def plausible_dob(cls, v):
        if v is None:
            return v
        today = date.today()
        age = today.year - v.year - ((today.month, today.day) < (v.month, v.day))
        if age < 18 or age > 100:
            raise ValueError("Customer must be between 18 and 100 years old")
        return v


class InternalCustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0)
    full_name: str = Field(max_length=100)
    email: str = Field(max_length=254)
    phone: str | None = Field(default=None, pattern=r"^[6-9]\d{9}$")
