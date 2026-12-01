from pydantic import BaseModel, ConfigDict, Field, field_validator

from coverwise_common.text import clean_text


class ProviderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    rating: float
    claim_settlement_ratio: float
    founded_year: int
    description: str


class ProviderBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    rating: float
    claim_settlement_ratio: float


class CategoryBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    name: str


class CategoryOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    icon: str
    plan_count: int


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category: CategoryBrief
    provider: ProviderBrief
    base_premium: float
    sum_insured: float
    term_years: int
    coverage_summary: str
    benefits: list[str]
    exclusions: list[str]
    features: dict
    min_age: int
    max_age: int
    is_popular: bool
    is_active: bool


def _clean_list(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    return [c for c in (clean_text(v) for v in values) if c]


class PlanBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=3, max_length=120)
    base_premium: float = Field(gt=0, le=1_000_000)
    sum_insured: float = Field(gt=0, le=100_000_000)
    term_years: int = Field(ge=1, le=40)
    coverage_summary: str = Field(default="", max_length=1000)
    benefits: list[str] = Field(default_factory=list, max_length=20)
    exclusions: list[str] = Field(default_factory=list, max_length=20)
    features: dict[str, str | int | float | bool] = Field(default_factory=dict)
    min_age: int = Field(default=18, ge=0, le=100)
    max_age: int = Field(default=65, ge=1, le=100)
    is_popular: bool = False

    @field_validator("name", "coverage_summary")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v)

    @field_validator("benefits", "exclusions")
    @classmethod
    def sanitize_list(cls, v):
        return _clean_list(v)


class PlanCreate(PlanBase):
    provider_id: int = Field(gt=0)
    category_slug: str = Field(pattern=r"^(health|life|motor|travel)$")


class PlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=3, max_length=120)
    base_premium: float | None = Field(default=None, gt=0, le=1_000_000)
    sum_insured: float | None = Field(default=None, gt=0, le=100_000_000)
    term_years: int | None = Field(default=None, ge=1, le=40)
    coverage_summary: str | None = Field(default=None, max_length=1000)
    benefits: list[str] | None = Field(default=None, max_length=20)
    exclusions: list[str] | None = Field(default=None, max_length=20)
    features: dict[str, str | int | float | bool] | None = None
    min_age: int | None = Field(default=None, ge=0, le=100)
    max_age: int | None = Field(default=None, ge=1, le=100)
    is_popular: bool | None = None
    is_active: bool | None = None

    @field_validator("name", "coverage_summary")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v)

    @field_validator("benefits", "exclusions")
    @classmethod
    def sanitize_list(cls, v):
        return _clean_list(v)
