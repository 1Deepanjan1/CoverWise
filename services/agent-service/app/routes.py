"""Agent API (through the gateway as /api/agents/... when the AI profile is on).

Admin: start advisory cases on demand, read runs and their audit trail, list review tasks, resume a paused run after
deciding on the existing admin endpoint, and work the support escalation queue. Customer: Ask CoverWise's support
agent (their own records, policy questions answered from the documents, "Talk to a person").
"""

import logging
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_ai.guardrails import check_user_input, mask_pii
from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin
from coverwise_common.text import clean_text

from . import escalations, memory, runner
from .database import database
from .graph import ReviewDecision
from .models import AgentRun, AgentStep, ReviewTask, SupportEscalation
from .state import Actor, AgentContext, CaseKind
from .tools import REGISTRY

logger = logging.getLogger("agent.routes")
router = APIRouter(prefix="/agents", tags=["agents"])

ADVISORY = "Advisory only: a person makes every claim, KYC and payment decision on the existing review screens."


class CaseStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["kyc_review", "claim_review", "fraud_screen"]
    subject_id: int = Field(gt=0)


class ResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agreed: bool | None = None  # did the agent's draft match the decision you made?
    note: str | None = Field(default=None, max_length=500)


class SupportMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=500)

    @field_validator("message")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v)


class SupportChat(SupportMessage):
    """One turn of an Ask CoverWise conversation with the support agent."""

    conversation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    escalate: bool = False  # the "Talk to a person" button
    plan_id: int | None = Field(default=None, gt=0)  # the page the customer is asking from
    category: Literal["health", "life", "motor", "travel"] | None = None


class EscalationResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v) or None


def _run_out(run: AgentRun) -> dict:
    return {
        "id": run.id,
        "kind": run.kind,
        "subject_type": run.subject_type,
        "subject_id": run.subject_id,
        "status": run.status,
        "error": run.error,
        "summary": run.summary,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "advisory": ADVISORY,
    }


def _request_id(request: Request) -> str | None:
    return request.headers.get("x-request-id")


@router.post("/cases", status_code=202)
def start_case(
    body: CaseStart,
    request: Request,
    background: BackgroundTasks,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    """Start an advisory run on demand (admin only). It stops at human review; nothing is decided automatically."""
    actor = Actor(user_id=admin.id, role="admin")
    kind = CaseKind(body.kind)
    run = runner.create_run(db, kind, body.subject_id, actor)
    state = runner.initial_state(run, actor)
    background.add_task(
        runner.execute, run.id, state, AgentContext(request_id=_request_id(request)), database.SessionLocal
    )
    return _run_out(run)


@router.get("/runs")
def list_runs(
    kind: str | None = None,
    subject_id: int | None = None,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    q = select(AgentRun).where(AgentRun.started_by_role == "admin")
    if kind:
        q = q.where(AgentRun.kind == kind)
    if subject_id:
        q = q.where(AgentRun.subject_id == subject_id)
    if status:
        q = q.where(AgentRun.status == status)
    return [_run_out(r) for r in db.scalars(q.order_by(AgentRun.created_at.desc()).limit(limit))]


@router.get("/runs/{run_id}")
def get_run(run_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    run = db.get(AgentRun, run_id)
    if run is None:
        raise ApiError(404, "Agent run not found")
    if not user.is_admin:
        # customers may read only their own support runs, and only the customer view
        if run.kind != CaseKind.CUSTOMER_MESSAGE or run.started_by != user.id:
            raise ApiError(404, "Agent run not found")
        return {"id": run.id, "status": run.status, **runner.customer_view(runner.state_values(run.id))}
    if run.kind == CaseKind.CUSTOMER_MESSAGE:
        return {**_run_out(run), "state": {"case_kind": run.kind, "errors": (run.summary or {}).get("errors")}}
    steps = db.scalars(select(AgentStep).where(AgentStep.run_id == run.id).order_by(AgentStep.id))
    return {
        **_run_out(run),
        "state": runner.admin_view(runner.state_values(run.id)),
        "steps": [
            {"node": s.node, "agent": s.agent, "status": s.status, "detail": s.detail, "duration_ms": s.duration_ms}
            for s in steps
        ],
    }


@router.post("/runs/{run_id}/resume")
def resume_run(
    run_id: str,
    body: ResumeRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    """Close the human-review step after deciding on the existing admin endpoint. Records agreement and the outcome."""
    run = db.get(AgentRun, run_id)
    if run is None or run.kind == CaseKind.CUSTOMER_MESSAGE:
        raise ApiError(404, "Agent run not found")
    if run.status != "WAITING_REVIEW":
        raise ApiError(409, f"This run is not waiting for review (status {run.status})", "NOT_WAITING")
    decision = ReviewDecision(reviewer_id=admin.id, agreed=body.agreed, note=body.note).model_dump()
    updated = runner.resume(run_id, decision, AgentContext(request_id=_request_id(request)), database.SessionLocal)
    if updated is None:
        raise ApiError(502, "The agent run could not be resumed")
    return _run_out(updated)


def _section(task: ReviewTask, key: str) -> dict:
    """One agent's block of the advisory draft. P0 drafts stored plain strings here (e.g. "fraud": "NOT_SCORED")."""
    advisory = task.advisory if isinstance(task.advisory, dict) else {}
    value = advisory.get(key)
    return value if isinstance(value, dict) else {}


def _risk_band(task: ReviewTask) -> str | None:
    """The fraud band (claims) or the duplicate-identity band (KYC) of the advisory draft."""
    return _section(task, "fraud").get("band") or _section(task, "kyc").get("band")


@router.get("/review-tasks")
def review_tasks(
    status: Literal["OPEN", "RESOLVED"] = "OPEN",
    kind: str | None = None,
    band: Literal["LOW", "MEDIUM", "HIGH", "NOT_CHECKED"] | None = None,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    """Review queue. `band` filters by the advisory fraud band (e.g. the admin's "high fraud risk" filter)."""
    q = select(ReviewTask).where(ReviewTask.status == status)
    if kind:
        q = q.where(ReviewTask.kind == kind)
    recent = db.scalars(q.order_by(ReviewTask.created_at.desc()).limit(200))
    tasks = [t for t in recent if not band or _risk_band(t) == band]
    return [
        {
            "id": t.id,
            "run_id": t.run_id,
            "kind": t.kind,
            "subject_type": t.subject_type,
            "subject_id": t.subject_id,
            "status": t.status,
            "advisory": t.advisory,
            "agreed": t.agreed,
            "observed_outcome": t.observed_outcome,
            "risk_band": _risk_band(t),
            "kyc_note": _section(t, "kyc").get("note"),
            "claim_suggestion": _section(t, "claim").get("suggestion"),
            "priority": (t.advisory or {}).get("priority") or "NORMAL",
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in tasks
    ]


@router.get("/tools")
def list_tools(admin: CurrentUser = Depends(require_admin)):
    """The tool registry: every tool is read-only; the list shows which agents may use it."""
    return [
        {
            "name": t.name,
            "description": t.description,
            "agents": sorted(t.agents),
            "scope": t.scope,
            "method": t.method,
            "read_only": True,
        }
        for t in REGISTRY.all()
    ]


def _customer_guard(user: CurrentUser, message: str) -> tuple[str, bool]:
    if user.is_admin:
        raise ApiError(403, "The support agent is for customers")
    guard = check_user_input(message, max_chars=500)
    if not guard.allowed:
        logger.warning("support_input_blocked", extra={"reason": guard.reason, "user_id": user.id})
        raise ApiError(400, "Please rephrase your question about your claims, KYC or policies.", "MESSAGE_REFUSED")
    return mask_pii(message)


def _run_support(db: Session, request: Request, user: CurrentUser, message: str, conversation: dict | None) -> str:
    actor = Actor(user_id=user.id, role="customer")
    run = runner.create_run(db, CaseKind.CUSTOMER_MESSAGE, user.id, actor)
    state = runner.initial_state(run, actor, message)
    if conversation is not None:
        state["conversation"] = conversation
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or None
    finished = runner.execute(
        run.id, state, AgentContext(user_token=token, request_id=_request_id(request)), database.SessionLocal
    )
    if finished is None:
        raise ApiError(502, "The support agent is unavailable right now")
    return run.id


@router.post("/support/messages")
def support_message(
    body: SupportMessage,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    """One-off question about the customer's own records (no conversation memory). Ask CoverWise uses /support/chat."""
    message, _ = _customer_guard(user, body.message)
    run_id = _run_support(db, request, user, message, None)
    return {"run_id": run_id, **runner.customer_view(runner.state_values(run_id))}


@router.post("/support/chat")
def support_chat(
    body: SupportChat,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    """Ask CoverWise for signed-in customers: own records, policy questions (existing assistant, cited), clarifying
    questions and "Talk to a person". Read-only: it never changes a policy, claim, KYC record or payment."""
    message, pii = _customer_guard(user, body.message)
    scope = {k: v for k, v in {"plan_id": body.plan_id, "category": body.category}.items() if v is not None}
    memory.cleanup_if_due()  # retention (at most once a day)
    conv = escalations.conversation_for(db, user.id, body.conversation_id, scope)
    if conv is None:
        raise ApiError(404, "Conversation not found")
    context = escalations.context(conv, body.escalate, memory.previous(db, user.id, conv.id))
    run_id = _run_support(db, request, user, message, context)
    values = runner.state_values(run_id)
    reply = runner.customer_view(values)["reply"] or {}
    rag = next((i["data"] for i in (values.get("evidence") or {}).values() if i.get("source") == "policy_answer"), None)
    escalations.remember(db, conv, message, reply, values, (rag or {}).get("conversation_id"))
    return {"conversation_id": conv.id, "run_id": run_id, "reply": reply, "pii_masked": pii}


@router.get("/support/history")
def support_history(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    """The customer's own recent Ask CoverWise conversations (topics, numbers, outcome; no message text) and support
    requests, within the retention period. Also the `my_support_history` tool's endpoint."""
    if user.is_admin:
        raise ApiError(403, "Chat history is for customers")
    return memory.history(db, user.id)


@router.delete("/support/history")
def clear_support_history(user: CurrentUser = Depends(get_current_user), db: Session = Depends(database.session)):
    """Clear chat history: the customer's conversations, their run checkpoints and assistant threads. Open support
    requests and the audit trail (without chat text) are kept for the support team."""
    if user.is_admin:
        raise ApiError(403, "Chat history is for customers")
    try:
        return memory.clear(db, user.id)
    except ApiError:
        raise ApiError(503, "Your chat history couldn't be cleared right now. Please try again.") from None


@router.get("/support/escalations")
def list_escalations(
    status: Literal["OPEN", "RESOLVED"] = "OPEN",
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    """The support team's queue of customers who asked for a person (or could not be answered twice)."""
    q = select(SupportEscalation).where(SupportEscalation.status == status)
    return [escalations.admin_out(e) for e in db.scalars(q.order_by(SupportEscalation.created_at.desc()).limit(200))]


@router.post("/support/escalations/{escalation_id}/resolve")
def resolve_escalation(
    escalation_id: int,
    body: EscalationResolve,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(database.session),
):
    """A person closes the escalation after contacting the customer. The agent never closes one."""
    row = db.get(SupportEscalation, escalation_id)
    if row is None:
        raise ApiError(404, "Escalation not found")
    if row.status != "OPEN":
        raise ApiError(409, "This escalation is already resolved", "NOT_OPEN")
    row.status, row.resolved_by, row.resolution_note = "RESOLVED", admin.id, body.note
    row.resolved_at = datetime.now(UTC)
    db.commit()
    return escalations.admin_out(row)
