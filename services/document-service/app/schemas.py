from datetime import datetime

from pydantic import BaseModel, ConfigDict

DOC_TYPES = ("policy_wording", "brochure", "claims_guide", "faq", "internal_guideline")
CATEGORIES = ("health", "life", "motor", "travel")
VISIBILITIES = ("customer", "admin")


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    filename: str
    size_bytes: int
    status: str
    error: str | None
    page_count: int
    chunk_count: int
    flagged_chunks: int
    created_at: datetime
    indexed_at: datetime | None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    doc_type: str
    category: str | None
    plan_id: int | None
    provider: str | None
    visibility: str
    is_active: bool
    current_version: int
    created_at: datetime
    updated_at: datetime
    versions: list[VersionOut]
