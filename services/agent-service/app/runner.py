"""Run lifecycle: start a case, execute the graph, pause at human review, resume, and expose filtered views."""

import logging
import uuid
from datetime import UTC, datetime

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session

from coverwise_common.errors import ApiError

from . import settings
from .graph import get_graph
from .models import AgentRun
from .state import ADMIN_KINDS, SUBJECT_TYPE, Actor, AgentContext, CaseKind, new_budget

logger = logging.getLogger("agent.runner")
ACTIVE = ("RUNNING", "WAITING_REVIEW")
REFUSAL_CODES = {"UNKNOWN_CASE_KIND", "ADMIN_ONLY", "CUSTOMER_ONLY", "WRONG_SUBJECT", "SUBJECT_NOT_FOUND"}


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 100}


def create_run(db: Session, kind: CaseKind, subject_id: int, actor: Actor) -> AgentRun:
    if kind in ADMIN_KINDS:
        open_run = db.scalar(
            select(AgentRun).where(
                AgentRun.kind == kind, AgentRun.subject_id == subject_id, AgentRun.status.in_(ACTIVE)
            )
        )
        if open_run is not None:
            raise ApiError(409, f"An agent run is already open for this case ({open_run.id})", "RUN_ALREADY_OPEN")
    run = AgentRun(
        id=uuid.uuid4().hex,
        kind=kind.value,
        subject_type=SUBJECT_TYPE[kind],
        subject_id=subject_id,
        status="RUNNING",
        started_by=actor.user_id,
        started_by_role=actor.role,
    )
    db.add(run)
    db.commit()
    return run


def initial_state(run: AgentRun, actor: Actor, message: str | None = None) -> dict:
    return {
        "run_id": run.id,
        "case_kind": CaseKind(run.kind).value,  # plain strings only in checkpoints
        "subject": {"type": run.subject_type, "id": run.subject_id},
        "actor": actor.model_dump(),
        "message": message,
        "evidence": {},
        "hitl": {"status": "not_started"},
        "budget": new_budget(
            settings.max_steps(), settings.max_tool_calls(), settings.run_timeout_seconds(), settings.max_model_calls()
        ),
    }


def _summary(values: dict) -> dict:
    """What the run row keeps: the advisory draft and codes, no evidence payloads."""
    return {
        "draft": values.get("draft"),
        "fraud_status": (values.get("fraud") or {}).get("status"),
        "fraud_band": (values.get("fraud") or {}).get("band"),
        "fraud_score": (values.get("fraud") or {}).get("score"),
        "kyc_note": (values.get("kyc") or {}).get("note"),
        "kyc_band": (values.get("kyc") or {}).get("band"),
        "claim_suggestion": (values.get("claim") or {}).get("suggestion"),
        "findings": len(values.get("findings") or []),
        "agents": values.get("completed_agents") or [],
        "errors": sorted({e["code"] for e in values.get("errors") or []}),
        "model_events": [
            {k: e.get(k) for k in ("agent", "feature", "status", "error")} for e in values.get("model_events") or []
        ],
        "hitl": values.get("hitl"),
    }


def _sync(run_id: str, db_factory) -> AgentRun | None:
    snapshot = get_graph().get_state(_config(run_id))
    values = snapshot.values or {}
    codes = {e["code"] for e in values.get("errors") or []}
    if snapshot.interrupts:
        status = "WAITING_REVIEW"
    elif codes & REFUSAL_CODES:
        status = "REFUSED"
    else:
        status = "COMPLETED"
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        if run is None:
            return None
        run.status, run.summary = status, _summary(values)
        run.error = next(iter(sorted(codes & REFUSAL_CODES)), None)
        if status != "WAITING_REVIEW":
            run.completed_at = datetime.now(UTC)
        db.commit()
        return run


def _fail(run_id: str, db_factory, exc: Exception) -> None:
    logger.warning("agent_run_failed", extra={"run_id": run_id, "error": type(exc).__name__})
    with db_factory() as db:
        run = db.get(AgentRun, run_id)
        if run is not None:
            run.status, run.error, run.completed_at = "FAILED", type(exc).__name__, datetime.now(UTC)
            db.commit()


def execute(run_id: str, state: dict, context: AgentContext, db_factory) -> AgentRun | None:
    try:
        get_graph().invoke(state, _config(run_id), context=context)
    except Exception as exc:  # noqa: BLE001 - recorded on the run; the API never shows internals
        _fail(run_id, db_factory, exc)
        return None
    run = _sync(run_id, db_factory)
    logger.info(
        "agent_run", extra={"run_id": run_id, "kind": state["case_kind"], "status": run.status if run else None}
    )
    return run


def resume(run_id: str, decision: dict, context: AgentContext, db_factory) -> AgentRun | None:
    try:
        get_graph().invoke(Command(resume=decision), _config(run_id), context=context)
    except Exception as exc:  # noqa: BLE001
        _fail(run_id, db_factory, exc)
        return None
    return _sync(run_id, db_factory)


def state_values(run_id: str) -> dict:
    return get_graph().get_state(_config(run_id)).values or {}


def admin_view(values: dict) -> dict:
    keys = (
        "case_kind",
        "subject",
        "trace",
        "tool_results",
        "evidence",
        "findings",
        "fraud",
        "kyc",
        "claim",
        "draft",
        "hitl",
        "budget",
        "errors",
        "completed_agents",
        "model_events",
    )
    return {k: values.get(k) for k in keys}


def customer_view(values: dict) -> dict:
    """Customers see their answer only: no evidence, findings, fraud data, drafts or traces."""
    return {"reply": values.get("reply")}
