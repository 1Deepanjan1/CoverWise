"""Agent-service tables: runs, their audited steps, and human review tasks.

The service owns no business data. These tables hold advisory output and the audit trail only; claims, KYC,
policies and payments stay in their own services and change only through those services' existing endpoints.
"""

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from coverwise_common.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # also the LangGraph thread_id
    kind: Mapped[str] = mapped_column(String(30), index=True)
    subject_type: Mapped[str] = mapped_column(String(30))
    subject_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(20), default="RUNNING", index=True)
    started_by: Mapped[int] = mapped_column(Integer)
    started_by_role: Mapped[str] = mapped_column(String(20))
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # advisory output, no PII
    error: Mapped[str | None] = mapped_column(String(80), nullable=True)  # error class / code only
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentStep(Base):
    """One executed graph node: the audit trail an admin sees as the run's trace."""

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    node: Mapped[str] = mapped_column(String(60))
    agent: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20))  # ok / waiting / error
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # route, tools, counts; never payloads
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReviewTask(Base):
    """A human decision point. The decision itself is made through the owning service's existing admin endpoint;
    this row records the advisory draft, whether the reviewer agreed, and the outcome observed afterwards."""

    __tablename__ = "review_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), unique=True)
    kind: Mapped[str] = mapped_column(String(30), index=True)
    subject_type: Mapped[str] = mapped_column(String(30))
    subject_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)  # OPEN / RESOLVED
    advisory: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agreed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_outcome: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupportConversation(Base):
    """One Ask CoverWise conversation with the support agent. Only masked customer text is kept (the last few turns,
    for the support team if the customer is escalated), never records fetched from other services."""

    __tablename__ = "support_conversations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    rag_conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # the assistant's thread
    pending: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the clarifying question awaiting an answer
    unresolved: Mapped[int] = mapped_column(Integer, default=0)  # consecutive turns without an answer
    scope: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # plan_id / category of the page asked from
    recent: Mapped[list | None] = mapped_column(JSON, nullable=True)  # last masked customer messages (max 6)
    turns: Mapped[int] = mapped_column(Integer, default=0)
    # P7 memory: identifiers only (claim/policy numbers), never statuses or record contents, so a follow-up always
    # fetches the current record. topic = what the last turn was about; topics/refs = the episode summary.
    topic: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{"intent": "claim_status", "refs": [...]}]
    topics: Mapped[list | None] = mapped_column(JSON, nullable=True)  # intents seen in this conversation
    refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # intent -> numbers the conversation was about
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)  # answered/clarified/escalated/unanswered
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


MEMORY_COLUMNS = {"topic": "JSON", "topics": "JSON", "refs": "JSON", "outcome": "VARCHAR(20)"}  # P7 migration


class SupportEscalation(Base):
    """A customer's request for a person. Only the support team closes it (closing is a human action)."""

    __tablename__ = "support_escalations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    reason: Mapped[str] = mapped_column(String(30))  # CUSTOMER_REQUEST / UNRESOLVED
    topics: Mapped[list | None] = mapped_column(JSON, nullable=True)  # intents, e.g. ["claim_status"]
    summary: Mapped[str] = mapped_column(Text)  # the customer's recent messages, PII-masked
    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)  # OPEN / RESOLVED
    resolved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def reference(self) -> str:
        return f"ESC-{self.id:05d}"
