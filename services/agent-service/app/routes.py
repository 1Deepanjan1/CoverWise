"""Agent API (through the gateway as /api/agents/... when the AI profile is on).

Admin: start advisory cases on demand, read runs and their audit trail, list review tasks, resume a paused run after
deciding on the existing admin endpoint. Customer: ask the support agent about their own records.
"""

import logging
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_ai.guardrails import check_user_input, mask_pii
from coverwise_common.errors import ApiError
from coverwise_common.security import CurrentUser, get_current_user, require_admin
from coverwise_common.text import clean_text

from . import runner
from .database import database
from .graph import ReviewDecision
from .models import AgentRun, AgentStep, ReviewTask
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


@router.post("/support/messages")
def support_message(
    body: SupportMessage,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(database.session),
):
    """Customer support agent (foundation): answers status questions from the customer's own records."""
    if user.is_admin:
        raise ApiError(403, "The support agent is for customers")
    guard = check_user_input(body.message, max_chars=500)
    if not guard.allowed:
        raise ApiError(400, "Please rephrase your question about your claims, KYC or policies.", "MESSAGE_REFUSED")
    message, _ = mask_pii(body.message)
    actor = Actor(user_id=user.id, role="customer")
    run = runner.create_run(db, CaseKind.CUSTOMER_MESSAGE, user.id, actor)
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or None
    finished = runner.execute(
        run.id,
        runner.initial_state(run, actor, message),
        AgentContext(user_token=token, request_id=_request_id(request)),
        database.SessionLocal,
    )
    if finished is None:
        raise ApiError(502, "The support agent is unavailable right now")
    return {"run_id": run.id, **runner.customer_view(runner.state_values(run.id))}
