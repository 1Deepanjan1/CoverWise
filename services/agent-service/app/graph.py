"""The CoverWise multi-agent graph (LangGraph).

    START -> supervisor -(kind)-> kyc_agent ----------------------------> assemble -> human_review -> record_outcome
                      \\--------> claim_agent [nests fraud_agent] -------/        (interrupt: a person decides)
                      \\--------> fraud_agent ----------------------------/
                      \\--------> support_agent -> END          (customer-facing; no decision to review)
                      \\--------> END   (refused: wrong role, unknown kind, wrong subject)
    A case whose subject does not exist ends at subject_missing, without a review task.

Each agent is a compiled subgraph with its own plan -> act loop (tool calling): the planner proposes read-only tool
calls, the executor authorises and runs them, and the loop continues until the planner has nothing left to do or the
run's budget is used up. The fraud_agent adds its own routing after the loop:
    plan <-> act -> score -(scored?)-> explain -(HIGH band?)-> escalate -> finish
(the score comes from claims-service's deterministic rules; explain never adds facts; escalate is advisory).
The kyc_agent does the same with customer-service's KYC assessment:
    plan <-> act -> assess -(pending/manual?)-> finish | -(duplicate identity?)-> identity_risk -> explain -> finish
The claim_agent (P3) works with claims-service's claim assessment and the policy wording (RAG), and calls the Fraud
agent as a nested subgraph (collaboration through LangGraph, not chat):
    plan <-> act -> assess -(pending/unavailable?)-> explain -> finish
                          -(no cover wording?)-> coverage_missing -> fraud_agent -> quality_gate -> explain -> finish
                          -(otherwise)-------------------------> fraud_agent -> quality_gate -> explain -> finish
The support_agent (P4) answers the customer from their own records and the policy documents:
    classify (intents per clause) -> plan <-> act (owner-scoped tools, the policy assistant) -> resolve
        -(asked for a person / unanswered twice?)-> escalate -> compose
        -(several claims / unclear topic?)-> compose (clarifying question)
        -(otherwise)-> compose
All agents read and write the same shared state (state.CaseState). Checkpoints are written
after every step, so a run that stops at human_review survives restarts and resumes where it left off.
"""

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select

from coverwise_common.text import clean_text

from . import agents, claim, escalations, fraud, kyc, llm, support, tools
from .checkpoint import get_checkpointer
from .database import database
from .models import AgentStep, ReviewTask
from .state import ADMIN_KINDS, SUBJECT_TYPE, AgentContext, Budget, CaseKind, CaseState, ToolCall, new_id
from .tools import CLAIM, FRAUD, KYC, SUPPORT

logger = logging.getLogger("agent.graph")

AGENT_FOR_KIND = {
    CaseKind.KYC_REVIEW: KYC,
    CaseKind.CLAIM_REVIEW: CLAIM,
    CaseKind.FRAUD_SCREEN: FRAUD,
    CaseKind.CUSTOMER_MESSAGE: SUPPORT,
}
Node = Callable[[CaseState, Runtime[AgentContext]], dict]


# ---------------------------------------------------------------- audit + budget wrapper
def _record_step(run_id: str | None, node: str, agent: str | None, status: str, detail: dict, start: float) -> None:
    if not run_id:
        return
    try:
        with database.SessionLocal() as db:
            db.add(
                AgentStep(
                    run_id=run_id,
                    node=node,
                    agent=agent,
                    status=status,
                    detail=detail,
                    duration_ms=int((time.monotonic() - start) * 1000),
                )
            )
            db.commit()
    except Exception as exc:  # noqa: BLE001 - auditing must not break the run; logged instead
        logger.warning("step_audit_failed", extra={"node": node, "error": type(exc).__name__})


def _detail(update: dict) -> dict:
    """What the audit trail keeps from a node's output: names, codes and counts, never payloads."""
    detail: dict = {}
    if update.get("route"):
        detail["route"] = update["route"]
    if update.get("pending_tool_calls"):
        detail["planned"] = [
            {"tool": c["tool"], "args": c["args"], "reason": c["reason"], "origin": c.get("origin", "rules")}
            for c in update["pending_tool_calls"]
        ]
    if update.get("model_events"):
        detail["model"] = [
            {k: e.get(k) for k in ("feature", "status", "error", "added", "rejected", "intents")}
            for e in update["model_events"]
        ]
    if update.get("tool_results"):
        detail["tools"] = [{"tool": r["tool"], "ok": r["ok"], "error": r["error"]} for r in update["tool_results"]]
    if update.get("errors"):
        detail["errors"] = [e["code"] for e in update["errors"]]
    if update.get("findings"):
        detail["findings"] = len(update["findings"])
    return detail


def audited(name: str, agent: str | None = None) -> Callable[[Node], Node]:
    def wrap(fn: Node) -> Node:
        def node(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
            start = time.monotonic()
            try:
                update = fn(state, runtime) or {}
            except GraphBubbleUp:  # interrupt(): the run is now waiting for a person
                _record_step(state.get("run_id"), name, agent, "waiting", {"hitl": "waiting_for_review"}, start)
                raise
            except Exception as exc:
                _record_step(state.get("run_id"), name, agent, "error", {"error": type(exc).__name__}, start)
                raise
            budget = dict(update.get("budget") or state.get("budget") or {})
            budget["steps"] = (state.get("budget") or {}).get("steps", 0) + 1
            update["budget"] = budget
            _record_step(state.get("run_id"), name, agent, "ok", _detail(update), start)
            return update

        node.__name__ = f"{name}_node"
        return node

    return wrap


# ---------------------------------------------------------------- supervisor
def supervisor(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Deterministic router: checks the case is allowed, then hands it to the right agent. No LLM."""
    kind = state.get("case_kind")
    role = (state.get("actor") or {}).get("role")
    subject = state.get("subject") or {}
    if kind not in {k.value for k in CaseKind}:
        code = "UNKNOWN_CASE_KIND"
    elif kind in ADMIN_KINDS and role != "admin":
        code = "ADMIN_ONLY"
    elif kind == CaseKind.CUSTOMER_MESSAGE and role != "customer":
        code = "CUSTOMER_ONLY"
    elif subject.get("type") != SUBJECT_TYPE[CaseKind(kind)]:
        code = "WRONG_SUBJECT"
    else:
        target = AGENT_FOR_KIND[CaseKind(kind)]
        route = {"id": new_id(), "from": "supervisor", "to": target, "reason": f"{kind} cases go to the {target}"}
        return {"route": route, "trace": [route]}
    route = {"id": new_id(), "from": "supervisor", "to": "end", "reason": code}
    return {"route": route, "trace": [route], "errors": [{"id": new_id(), "node": "supervisor", "code": code}]}


def after_supervisor(state: CaseState) -> str:
    return state["route"]["to"]


# ---------------------------------------------------------------- agent subgraphs (plan -> act loop)
def _loop_nodes(agent: str, done: str):
    """The plan -> act tool loop every agent shares. `done` is the node to go to when nothing is left to look up."""

    def plan_node(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
        exhausted = Budget(**state["budget"]).exhausted()
        if exhausted:
            route = {"id": new_id(), "from": agent, "to": done, "reason": exhausted}
            return {
                "pending_tool_calls": [],
                "route": route,
                "errors": [{"id": new_id(), "node": f"{agent}.plan", "code": exhausted}],
            }
        calls = agents.plan(agent, state)
        update: dict = {}
        if llm.enabled("plan") and llm.calls_left(state):  # P6: validated model proposals on top of the rules
            calls, model_event, budget = llm.plan(agent, state, calls, runtime.context.user_token)
            update = {"model_events": [model_event], "budget": budget}
        reason = f"{len(calls)} tool call(s) planned" if calls else "nothing left to look up"
        return {
            **update,
            "pending_tool_calls": calls,
            "route": {"id": new_id(), "from": agent, "to": "act" if calls else done, "reason": reason},
        }

    def act_node(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
        results, gathered = [], {}
        budget = dict(state["budget"])
        merged = {**state, "evidence": dict(state.get("evidence") or {})}
        for raw in state.get("pending_tool_calls") or []:
            if budget["tool_calls"] >= budget["max_tool_calls"]:
                break
            call = ToolCall(**raw)
            result, item = tools.execute(call, merged, runtime.context.user_token, runtime.context.request_id)
            budget["tool_calls"] += 1
            results.append(result)
            gathered.update(item)
            merged["evidence"].update(item)  # later calls in the same round can use earlier results
        return {"tool_results": results, "evidence": gathered, "pending_tool_calls": [], "budget": budget}

    def after_plan(state: CaseState) -> str:
        return "act" if state.get("pending_tool_calls") else done

    return plan_node, act_node, after_plan


def _finish_node(agent: str, finish: Callable[[CaseState], dict]) -> Node:
    def finish_node(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
        update = finish(state) or {}
        update["completed_agents"] = [agent]
        return update

    return finish_node


def build_agent(agent: str, finish: Callable[[CaseState], dict]):
    plan_node, act_node, after_plan = _loop_nodes(agent, "finish")
    graph = StateGraph(CaseState, context_schema=AgentContext)
    graph.add_node("plan", audited("plan", agent)(plan_node))
    graph.add_node("act", audited("act", agent)(act_node))
    graph.add_node("finish", audited("finish", agent)(_finish_node(agent, finish)))
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, {"act": "act", "finish": "finish"})
    graph.add_edge("act", "plan")  # observe the results, then plan again
    graph.add_edge("finish", END)
    return graph.compile(name=agent)


# ---------------------------------------------------------------- Fraud Detection Agent (P1)
def _route(to: str, reason: str, agent: str = FRAUD) -> dict:
    route = {"id": new_id(), "from": agent, "to": to, "reason": reason}
    return {"route": route, "trace": [route]}


def fraud_score(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Reads the deterministic score into the shared state and routes on it (no LLM)."""
    result = fraud.score(state)
    if result["status"] != "SCORED":
        update = _route("finish", f"fraud score unavailable ({result.get('error') or 'no result'})")
    else:
        update = _route("explain", f"band {result['band']} (score {result['score']}): explain the signals")
    return {"fraud": result, "findings": fraud.findings(result), **update}


def after_score(state: CaseState) -> str:
    return "explain" if (state.get("fraud") or {}).get("status") == "SCORED" else "finish"


def fraud_explain(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    current = state["fraud"]
    explained = {**current, "explanation": fraud.explain(current)}
    high = current.get("band") == "HIGH"
    update = (
        _route("escalate", "HIGH band: flag for priority human review")
        if high
        else _route("finish", f"{current.get('band')} band: back to the case")
    )
    return {"fraud": explained, **update}


def after_explain(state: CaseState) -> str:
    return "escalate" if (state.get("fraud") or {}).get("band") == "HIGH" else "finish"


def fraud_escalate(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Advisory escalation: priority flag on the review task. Nothing is changed in any other service."""
    return {"fraud": fraud.escalation(state["fraud"]), **_route("finish", "priority review requested (advisory)")}


def build_fraud_agent():
    """plan <-> act (evidence) -> score -(band?)-> explain -(HIGH?)-> escalate -> finish."""
    plan_node, act_node, after_plan = _loop_nodes(FRAUD, "score")
    graph = StateGraph(CaseState, context_schema=AgentContext)
    graph.add_node("plan", audited("plan", FRAUD)(plan_node))
    graph.add_node("act", audited("act", FRAUD)(act_node))
    graph.add_node("score", audited("score", FRAUD)(fraud_score))
    graph.add_node("explain", audited("explain", FRAUD)(fraud_explain))
    graph.add_node("escalate", audited("escalate", FRAUD)(fraud_escalate))
    graph.add_node("finish", audited("finish", FRAUD)(_finish_node(FRAUD, _finish_fraud)))
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, {"act": "act", "score": "score"})
    graph.add_edge("act", "plan")
    graph.add_conditional_edges("score", after_score, {"explain": "explain", "finish": "finish"})
    graph.add_conditional_edges("explain", after_explain, {"escalate": "escalate", "finish": "finish"})
    graph.add_edge("escalate", "finish")
    graph.add_edge("finish", END)
    return graph.compile(name=FRAUD)


def _finish_kyc(state: CaseState) -> dict:
    route = {"id": new_id(), "from": KYC, "to": "assemble", "reason": "KYC assessment complete; back to the case"}
    return {"route": route, "trace": [route]}


# ---------------------------------------------------------------- KYC Verification Agent (P2)
def kyc_assess(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Reads the deterministic assessment into the shared state and routes on it (no LLM)."""
    result = kyc.assess(state)
    status, band = result["status"], result.get("band")
    if status == "CHECKS_PENDING":
        update = _route("finish", "automatic checks still running: no note yet, recheck later", KYC)
    elif status in ("MANUAL_CHECK", "UNAVAILABLE"):
        update = _route("finish", f"manual check needed ({result.get('error') or status})", KYC)
    elif band in ("MEDIUM", "HIGH"):
        update = _route("identity_risk", f"duplicate identity indicators: band {band}", KYC)
    else:
        risk = "not checked (ID number unreadable)" if band == "NOT_CHECKED" else "LOW"
        update = _route("explain", f"note {result['note']}, identity risk {risk}: short path", KYC)
    # the stored check findings stand in only when no assessment is available
    found = kyc.findings(result) if result["status"] != "UNAVAILABLE" else agents.kyc_findings(state)
    return {"kyc": result, "findings": found, **update}


def after_kyc_assess(state: CaseState) -> str:
    current = state.get("kyc") or {}
    if current.get("status") != "ASSESSED":
        return "finish"
    return "identity_risk" if current.get("band") in ("MEDIUM", "HIGH") else "explain"


def kyc_identity_risk(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Mandatory for duplicate identity indicators. Advisory: priority flag and a fraud-screen suggestion only."""
    updated = kyc.identity_risk(state["kyc"])
    reason = "priority review requested (advisory)" if updated["priority"] == "HIGH" else "identity risk recorded"
    return {"kyc": updated, **_route("explain", reason, KYC)}


def kyc_explain(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    current = state["kyc"]
    return {"kyc": {**current, "explanation": kyc.explain(current)}, **_route("finish", "note explained", KYC)}


def build_kyc_agent():
    """plan <-> act (evidence) -> assess -(pending/manual?)-> finish
    -(duplicate identity?)-> identity_risk -> explain -> finish
    -(otherwise)-> explain -> finish"""
    plan_node, act_node, after_plan = _loop_nodes(KYC, "assess")
    graph = StateGraph(CaseState, context_schema=AgentContext)
    graph.add_node("plan", audited("plan", KYC)(plan_node))
    graph.add_node("act", audited("act", KYC)(act_node))
    graph.add_node("assess", audited("assess", KYC)(kyc_assess))
    graph.add_node("identity_risk", audited("identity_risk", KYC)(kyc_identity_risk))
    graph.add_node("explain", audited("explain", KYC)(kyc_explain))
    graph.add_node("finish", audited("finish", KYC)(_finish_node(KYC, _finish_kyc)))
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, {"act": "act", "assess": "assess"})
    graph.add_edge("act", "plan")
    graph.add_conditional_edges(
        "assess", after_kyc_assess, {"identity_risk": "identity_risk", "explain": "explain", "finish": "finish"}
    )
    graph.add_edge("identity_risk", "explain")
    graph.add_edge("explain", "finish")
    graph.add_edge("finish", END)
    return graph.compile(name=KYC)


# ---------------------------------------------------------------- Claim Assessment Agent (P3)
def claim_assess(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Reads the deterministic assessment and the cited wording into the shared state and routes on it (no LLM)."""
    result = claim.assess(state)
    status = result["status"]
    if status == "DOCUMENTS_PENDING":
        update = _route("explain", "document checks still running: no suggestion yet, prepare again later", CLAIM)
    elif status == "UNAVAILABLE":
        update = _route(
            "explain", f"assessment unavailable ({result.get('error') or 'no result'}): manual review", CLAIM
        )
    elif not result["coverage"]["cover_cited"]:
        update = _route("coverage_missing", "no policy wording confirms the cover", CLAIM)
    else:
        update = _route(FRAUD, "hand-off: screen the claim for fraud signals before the quality gate", CLAIM)
    found = claim.findings(result) if status != "UNAVAILABLE" else []
    return {"claim": result, "findings": found, **update}


def after_claim_assess(state: CaseState) -> str:
    current = state.get("claim") or {}
    if current.get("status") != "ASSESSED":
        return "explain"
    return FRAUD if current["coverage"]["cover_cited"] else "coverage_missing"


def claim_coverage_missing(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """The coverage-evidence-missing path: recorded, then the fraud screen still runs."""
    return {
        "claim": claim.coverage_missing(state["claim"]),
        **_route(FRAUD, "hand-off: screen the claim for fraud signals (cover not confirmed)", CLAIM),
    }


def claim_quality_gate(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Code-only gate after the Fraud agent: it can lower the suggestion, never raise it."""
    gated = claim.quality_gate(state["claim"], state.get("fraud"))
    rules = [g["rule"] for g in gated.get("quality_gate") or []]
    reason = f"lowered to NEEDS_INFORMATION ({', '.join(rules)})" if rules else f"{gated.get('suggestion')} kept"
    return {"claim": gated, **_route("explain", reason, CLAIM)}


def claim_explain(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    current = state["claim"]
    return {
        "claim": {**current, "explanation": claim.explain(current)},
        **_route("finish", "assessment explained", CLAIM),
    }


def _finish_claim(state: CaseState) -> dict:
    route = {"id": new_id(), "from": CLAIM, "to": "assemble", "reason": "claim assessment complete; back to the case"}
    return {"findings": agents.claim_findings(state), "route": route, "trace": [route]}


def build_claim_agent():
    """plan <-> act (evidence + wording) -> assess -(pending/unavailable?)-> explain -> finish
    -(no cover wording?)-> coverage_missing -> fraud_agent (nested subgraph) -> quality_gate -> explain -> finish
    -(otherwise)-> fraud_agent (nested subgraph) -> quality_gate -> explain -> finish"""
    plan_node, act_node, after_plan = _loop_nodes(CLAIM, "assess")
    graph = StateGraph(CaseState, context_schema=AgentContext)
    graph.add_node("plan", audited("plan", CLAIM)(plan_node))
    graph.add_node("act", audited("act", CLAIM)(act_node))
    graph.add_node("assess", audited("assess", CLAIM)(claim_assess))
    graph.add_node("coverage_missing", audited("coverage_missing", CLAIM)(claim_coverage_missing))
    graph.add_node(FRAUD, build_fraud_agent())  # collaboration: the Fraud agent's own compiled subgraph
    graph.add_node("quality_gate", audited("quality_gate", CLAIM)(claim_quality_gate))
    graph.add_node("explain", audited("explain", CLAIM)(claim_explain))
    graph.add_node("finish", audited("finish", CLAIM)(_finish_node(CLAIM, _finish_claim)))
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, {"act": "act", "assess": "assess"})
    graph.add_edge("act", "plan")
    graph.add_conditional_edges(
        "assess", after_claim_assess, {FRAUD: FRAUD, "coverage_missing": "coverage_missing", "explain": "explain"}
    )
    graph.add_edge("coverage_missing", FRAUD)
    graph.add_edge(FRAUD, "quality_gate")
    graph.add_edge("quality_gate", "explain")
    graph.add_edge("explain", "finish")
    graph.add_edge("finish", END)
    return graph.compile(name=CLAIM)


def _finish_fraud(state: CaseState) -> dict:
    route = {"id": new_id(), "from": FRAUD, "to": "assemble", "reason": "fraud screen complete; back to the case"}
    return {"route": route, "trace": [route]}


# ---------------------------------------------------------------- Customer Support Agent (P4)
def support_classify(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Rules only: intents per clause, the policy part of the message, references, answers to our last question."""
    conversation = state.get("conversation") or {}
    message = state.get("message") or ""
    found = support.classify(message, conversation, bool(conversation.get("escalate")))
    update: dict = {}
    if llm.should_classify(
        found, message, conversation
    ):  # P6: the rules found nothing; a model may label it (validated)
        found, model_event, budget = llm.classify(found, message, conversation, state)
        update = {"model_events": [model_event], **({"budget": budget} if budget else {})}
    by = " (model)" if found.get("classified_by") == "model" else ""
    reason = f"intents {', '.join(found['intents']) or 'none'}{by} in {found['clauses']} clause(s)"
    return {**update, "support": found, **_route("plan", reason, SUPPORT)}


def support_resolve(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    decision = support.resolve(state)
    to = "escalate" if decision["next"] == "escalate" else "compose"
    return {
        "support": {**(state.get("support") or {}), "resolution": decision},
        **_route(to, decision["reason"], SUPPORT),
    }


def after_support_resolve(state: CaseState) -> str:
    return "escalate" if ((state.get("support") or {}).get("resolution") or {}).get("next") == "escalate" else "compose"


def support_escalate(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Hand-off to a person: an escalation row in agent-service's own table. Nothing else is changed."""
    intents = (state.get("support") or {}).get("intents") or []
    reason = "CUSTOMER_REQUEST" if "human" in intents else "UNRESOLVED"
    created = escalations.create(state, reason)
    update = {"support": {**(state.get("support") or {}), "escalation": created}}
    return {**update, **_route("compose", f"escalated to the support team ({reason})", SUPPORT)}


def _finish_support(state: CaseState) -> dict:
    return {"reply": support.compose(state)}


def build_support_agent():
    """classify -> plan <-> act -> resolve -(person?)-> escalate -> compose
    -(otherwise)-> compose (an answer or a clarifying question)"""
    plan_node, act_node, after_plan = _loop_nodes(SUPPORT, "resolve")
    graph = StateGraph(CaseState, context_schema=AgentContext)
    graph.add_node("classify", audited("classify", SUPPORT)(support_classify))
    graph.add_node("plan", audited("plan", SUPPORT)(plan_node))
    graph.add_node("act", audited("act", SUPPORT)(act_node))
    graph.add_node("resolve", audited("resolve", SUPPORT)(support_resolve))
    graph.add_node("escalate", audited("escalate", SUPPORT)(support_escalate))
    graph.add_node("compose", audited("compose", SUPPORT)(_finish_node(SUPPORT, _finish_support)))
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "plan")
    graph.add_conditional_edges("plan", after_plan, {"act": "act", "resolve": "resolve"})
    graph.add_edge("act", "plan")
    graph.add_conditional_edges("resolve", after_support_resolve, {"escalate": "escalate", "compose": "compose"})
    graph.add_edge("escalate", "compose")
    graph.add_edge("compose", END)
    return graph.compile(name=SUPPORT)


def after_agent(state: CaseState) -> str:
    """Admin cases go to a person; a case whose subject does not exist ends without a review task."""
    if any(
        r.get("error") == "UPSTREAM_404" and r["tool"] in ("claim_review_bundle", "kyc_submission_summary")
        for r in state.get("tool_results") or []
    ):
        return "subject_missing"
    return "assemble"


# ---------------------------------------------------------------- draft, human review, outcome
def assemble(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    return {"draft": agents.draft(state)}


def subject_missing(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    route = {"id": new_id(), "from": "supervisor", "to": "end", "reason": "SUBJECT_NOT_FOUND"}
    return {
        "route": route,
        "trace": [route],
        "errors": [{"id": new_id(), "node": "subject_missing", "code": "SUBJECT_NOT_FOUND"}],
    }


class ReviewDecision(BaseModel):
    """What the reviewer sends when resuming. Their actual decision was made on the existing admin endpoint."""

    model_config = ConfigDict(extra="forbid")

    reviewer_id: int
    agreed: bool | None = None
    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def sanitize(cls, v):
        return clean_text(v) or None


def _open_task(state: CaseState) -> int:
    with database.SessionLocal() as db:
        task = db.scalar(select(ReviewTask).where(ReviewTask.run_id == state["run_id"]))
        if task is None:  # human_review runs again on resume: create the task only once
            subject = state["subject"]
            task = ReviewTask(
                run_id=state["run_id"],
                kind=state["case_kind"],
                subject_type=subject["type"],
                subject_id=subject["id"],
                advisory=state.get("draft"),
            )
            db.add(task)
            db.commit()
        return task.id


def human_review(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Mandatory pause. The run is checkpointed and waits until an admin resumes it (POST /agents/runs/{id}/resume)."""
    task_id = _open_task(state)
    raw = interrupt(
        {
            "review_task_id": task_id,
            "case_kind": state["case_kind"],
            "subject": state["subject"],
            "advisory": True,
            "decide_with": "the existing admin review endpoint; the agent never decides",
        }
    )
    try:
        decision = ReviewDecision.model_validate(raw)
    except ValidationError:
        return {
            "hitl": {"status": "invalid_resume", "review_task_id": task_id},
            "errors": [{"id": new_id(), "node": "human_review", "code": "INVALID_RESUME"}],
        }
    return {"hitl": {"status": "reviewed", "review_task_id": task_id, **decision.model_dump()}}


OUTCOME_TOOL = {
    CaseKind.CLAIM_REVIEW: (CLAIM, "claim_review_bundle", "claim_id"),
    CaseKind.FRAUD_SCREEN: (FRAUD, "claim_review_bundle", "claim_id"),
    CaseKind.KYC_REVIEW: (KYC, "kyc_submission_summary", "submission_id"),
}


def _observed(kind: str, data) -> str | None:
    if not isinstance(data, dict):
        return None
    if kind == CaseKind.KYC_REVIEW:
        return data.get("review_decision") or "NOT_DECIDED"
    return (data.get("claim") or {}).get("status")


def record_outcome(state: CaseState, runtime: Runtime[AgentContext]) -> dict:
    """Reads (never writes) the subject's current state to record what the person actually decided."""
    kind = CaseKind(state["case_kind"])
    agent, tool, arg = OUTCOME_TOOL[kind]
    call = ToolCall(
        id=new_id(), agent=agent, tool=tool, args={arg: state["subject"]["id"]}, reason="Observe the decision"
    )
    result, item = tools.execute(call, state, None, runtime.context.request_id)
    outcome = _observed(kind, next(iter(item.values()))["data"]) if item else None
    hitl = state.get("hitl") or {}
    with database.SessionLocal() as db:
        task = db.scalar(select(ReviewTask).where(ReviewTask.run_id == state["run_id"]))
        if task is not None:
            task.status, task.resolved_at = "RESOLVED", datetime.now(UTC)
            task.reviewer_id, task.agreed, task.note = hitl.get("reviewer_id"), hitl.get("agreed"), hitl.get("note")
            task.observed_outcome = outcome
            db.commit()
    return {"hitl": {**hitl, "observed_outcome": outcome}, "tool_results": [result]}


# ---------------------------------------------------------------- the parent graph
def build_graph(checkpointer=None):
    graph = StateGraph(CaseState, context_schema=AgentContext)
    graph.add_node("supervisor", audited("supervisor")(supervisor))
    graph.add_node(KYC, build_kyc_agent())
    graph.add_node(CLAIM, build_claim_agent())
    graph.add_node(FRAUD, build_fraud_agent())
    graph.add_node(SUPPORT, build_support_agent())
    graph.add_node("assemble", audited("assemble")(assemble))
    graph.add_node("subject_missing", audited("subject_missing")(subject_missing))
    graph.add_node("human_review", audited("human_review")(human_review))
    graph.add_node("record_outcome", audited("record_outcome")(record_outcome))

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor", after_supervisor, {KYC: KYC, CLAIM: CLAIM, FRAUD: FRAUD, SUPPORT: SUPPORT, "end": END}
    )
    graph.add_conditional_edges(KYC, after_agent, {"assemble": "assemble", "subject_missing": "subject_missing"})
    graph.add_conditional_edges(CLAIM, after_agent, {"assemble": "assemble", "subject_missing": "subject_missing"})
    graph.add_conditional_edges(FRAUD, after_agent, {"assemble": "assemble", "subject_missing": "subject_missing"})
    graph.add_edge(SUPPORT, END)
    graph.add_edge("subject_missing", END)
    graph.add_edge("assemble", "human_review")
    graph.add_edge("human_review", "record_outcome")
    graph.add_edge("record_outcome", END)
    return graph.compile(checkpointer=checkpointer, name="coverwise_agents")


_graph = None
_graph_lock = threading.Lock()


def get_graph():
    global _graph
    with _graph_lock:
        if _graph is None:
            _graph = build_graph(get_checkpointer())
        return _graph


def reset_for_tests() -> None:
    global _graph
    with _graph_lock:
        _graph = None
