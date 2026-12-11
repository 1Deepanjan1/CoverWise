from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CategoryT = Literal["health", "life", "motor", "travel"]


class ChunkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ordinal: int = Field(ge=0)
    section: str = Field(max_length=200)
    section_type: Literal["cover", "exclusion", "waiting_period", "claims", "general"]
    page_from: int = Field(ge=1)
    page_to: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=12_000)


class IndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: int = Field(gt=0)
    version: int = Field(gt=0)
    title: str = Field(max_length=200)
    doc_type: str = Field(max_length=30)
    category: CategoryT | None = None
    plan_id: int | None = None
    provider: str | None = Field(default=None, max_length=100)
    visibility: Literal["customer", "admin"]
    chunks: list[ChunkIn] = Field(min_length=1, max_length=2000)


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    role: Literal["customer", "admin"] = "customer"
    category: CategoryT | None = None
    plan_id: int | None = None
    top_n: int = Field(default=6, ge=1, le=20)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=36, pattern=r"^[0-9a-f-]{36}$")
    category: CategoryT | None = None
    plan_id: int | None = Field(default=None, gt=0)
    stream: bool = True


class Citation(BaseModel):
    n: int
    document_id: int
    title: str
    section: str
    page_from: int
    page_to: int
    plan_id: int | None = None  # the plan the cited document belongs to; None = a general document


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: int
    answer: str
    citations: list[Citation]
    refused: bool
    reason: str | None = None
    cached: bool = False
    pii_masked: bool = False
    grounding: dict | None = None  # {"supported_sentences", "dropped_sentences", "score"} for answered questions


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: int = Field(gt=0)
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=500)


class PurgeRequest(BaseModel):
    """P7: delete assistant threads. One customer's (user_id), and/or specific threads (conversation_ids)."""

    model_config = ConfigDict(extra="forbid")
    user_id: int | None = Field(default=None, ge=1)
    conversation_ids: list[str] | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def _something_to_delete(self):
        if self.user_id is None and not self.conversation_ids:
            raise ValueError("user_id or conversation_ids is required")
        return self
