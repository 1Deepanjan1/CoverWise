"""Shared LangGraph state for every CoverWise agent.

One state flows through the supervisor, the agent subgraphs and the human-review step. Nodes return only the keys
they change; list keys use append reducers and `evidence` merges, so several agents can add to the same case.

The checkpointed state holds plain JSON values (validated with the Pydantic models below at the boundaries), never
secrets: a customer's access token travels in the run-time context (AgentContext), which LangGraph does not save.
"""

import time
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class CaseKind(StrEnum):
    KYC_REVIEW = "kyc_review"
    CLAIM_REVIEW = "claim_review"
    FRAUD_SCREEN = "fraud_screen"
    CUSTOMER_MESSAGE = "customer_message"


ADMIN_KINDS = {CaseKind.KYC_REVIEW, CaseKind.CLAIM_REVIEW, CaseKind.FRAUD_SCREEN}
SUBJECT_TYPE = {
    CaseKind.KYC_REVIEW: "kyc_submission",
    CaseKind.CLAIM_REVIEW: "claim",
    CaseKind.FRAUD_SCREEN: "claim",
    CaseKind.CUSTOMER_MESSAGE: "customer",
}


class Actor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int
    role: Literal["admin", "customer"]


class Subject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["claim", "kyc_submission", "customer"]
    id: int


class ToolCall(BaseModel):
    """A request from an agent's planner to run one registered tool. The executor decides whether it may run."""

    model_config = ConfigDict(extra="forbid")

    id: str
    agent: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""
    origin: Literal["rules", "model"] = "rules"  # P6: who proposed it; the executor checks both the same way


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str
    agent: str
    tool: str
    ok: bool
    error: str | None = None  # an error CODE (e.g. TOOL_NOT_ALLOWED, UPSTREAM_404), never upstream text
    evidence_key: str | None = None
    call_key: str | None = None  # the evidence key the call targets, also when it failed (planner: do not retry)
    duration_ms: int = 0


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str  # tool name
    ref: str  # e.g. "claim:12", "policy:4"
    fetched_at: float
    data: Any


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_steps: int
    max_tool_calls: int
    deadline: float
    steps: int = 0
    tool_calls: int = 0
    model_calls: int = 0  # P6: model-assisted classify/plan calls (checkpoints from before P6 default to 0)
    max_model_calls: int = 0

    def exhausted(self) -> str | None:
        if self.steps >= self.max_steps:
            return "STEP_LIMIT"
        if self.tool_calls >= self.max_tool_calls:
            return "TOOL_CALL_LIMIT"
        if time.time() >= self.deadline:
            return "TIME_LIMIT"
        return None


def merge_dict(left: dict | None, right: dict | None) -> dict:
    return {**(left or {}), **(right or {})}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _item_key(item):
    if isinstance(item, dict):
        return item.get("id") or item.get("call_id") or repr(sorted(item.items()))
    return item


def append_unique(left: list | None, right: list | None) -> list:
    """Append reducer that skips items already present (by "id"/"call_id", else by value).

    A compiled subgraph used as a node returns its whole final state, including the list items it received from the
    parent; plain list concatenation would duplicate them (the same reason LangGraph's add_messages dedupes by id).
    """
    out = list(left or [])
    seen = {_item_key(i) for i in out}
    for item in right or []:
        key = _item_key(item)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


class CaseState(TypedDict, total=False):
    run_id: str
    case_kind: str
    subject: dict  # Subject
    actor: dict  # Actor
    message: str | None  # customer_message: the customer's (masked) question
    pending_tool_calls: list[dict]  # ToolCall list from the current planner; replaced each round
    completed_agents: Annotated[list[str], append_unique]
    tool_results: Annotated[list[dict], append_unique]  # ToolResult
    evidence: Annotated[dict, merge_dict]  # evidence key -> EvidenceItem
    findings: Annotated[list[dict], append_unique]  # {agent, code, severity, message, evidence_key}
    fraud: dict | None  # admin-only: the Fraud agent's copy of the deterministic score (P1)
    kyc: dict | None  # admin-only: the KYC agent's copy of the deterministic assessment (P2)
    claim: dict | None  # admin-only: Claim agent assessment (rules + cited wording + quality gate, P3)
    draft: dict | None  # advisory output for the human reviewer
    reply: dict | None  # customer_message: customer-safe answer
    conversation: dict | None  # customer_message: conversation context (pending question, unresolved turns, scope)
    support: dict | None  # customer_message: intents, references, resolution and escalation for this turn
    route: dict  # last routing decision {"from", "to", "reason"}
    trace: Annotated[list[dict], append_unique]  # routing and hand-off history (no payloads)
    hitl: dict  # human-in-the-loop status
    budget: dict  # Budget
    errors: Annotated[list[dict], append_unique]  # {node, code}
    model_events: Annotated[list[dict], append_unique]  # P6: model-assisted steps {agent, feature, status, error}


@dataclass(frozen=True)
class AgentContext:
    """Run-time context (LangGraph `context`): available to nodes, never written to a checkpoint."""

    user_token: str | None = None
    request_id: str | None = None


def new_budget(max_steps: int, max_tool_calls: int, timeout_seconds: float, max_model_calls: int = 0) -> dict:
    return Budget(
        max_steps=max_steps,
        max_tool_calls=max_tool_calls,
        deadline=time.time() + timeout_seconds,
        max_model_calls=max_model_calls,
    ).model_dump()
