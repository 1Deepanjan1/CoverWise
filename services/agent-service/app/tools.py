"""Tool registry and executor: the only way an agent touches data in other services.

Every tool is READ-ONLY and checked at four levels before it runs:
  1. agent allow-list: the tool must be registered for the calling agent;
  2. role: "admin" tools need an admin actor and use the internal service token; "owner" tools need a customer actor
     and call the owning service's PUBLIC endpoint with the customer's own JWT, so that service enforces ownership;
  3. arguments: validated with the tool's Pydantic model;
  4. case binding: id arguments must belong to the case (the subject, or ids found in evidence already gathered),
     so a planner (later an LLM) cannot wander to other customers' records.

The registry refuses, at import time, any tool that is not a GET (the exceptions are the read-only policy wording
search and, for the support agent, the existing policy assistant, which only answers from the documents) or whose
path looks like a decision route (review, approve, verify, payments, ...). The one payment path an agent may read is
the customer's own payment history (GET /payments with the customer's token). Agents therefore have no way to
approve claims, verify identities or move money: those stay human actions on the existing endpoints.
"""

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coverwise_common import config
from coverwise_common.errors import ApiError
from coverwise_common.http import call_service

from . import settings
from .state import EvidenceItem, ToolCall, ToolResult

logger = logging.getLogger("agent.tools")

# POSTs that only read: the policy wording search (admin agents) and the policy assistant's answer endpoint (support
# agent, customer's token; it answers from the documents with citations and stores only the customer's own chat).
READ_ONLY_POSTS = {("rag", "/internal/search"), ("rag", "/assistant/chat")}
# Owner GETs exempt from the decision-segment check: the customer's own payment history is read-only status.
READ_ONLY_OWNER_GETS = {("payment", "/payments")}
# Path segments of decision or write routes in any CoverWise service. A tool path containing one is refused.
DECISION_SEGMENTS = {
    "review",
    "recheck",
    "approve",
    "reject",
    "activate",
    "renew",
    "verify",
    "cancel",
    "delete",
    "retention",
    "run",
    "purchase",
    "admin",
    "file",
    "payments",
    "reconcile",
}


def _decision_route(path: str) -> bool:
    segments = [s.lower() for s in re.split(r"[/?]", path) if s]
    return any(s in DECISION_SEGMENTS or s.startswith("payment") for s in segments)


# ---------------------------------------------------------------- argument models
class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class ClaimArgs(_Args):
    claim_id: int = Field(gt=0)


class PolicyArgs(_Args):
    policy_id: int = Field(gt=0)


class UserArgs(_Args):
    user_id: int = Field(gt=0)


class SubmissionArgs(_Args):
    submission_id: int = Field(gt=0)


class PolicyAnswerArgs(_Args):
    """The policy part of a customer's message, answered by the existing assistant (RAG, citations, guardrails)."""

    question: str = Field(min_length=3, max_length=500)
    plan_id: int | None = Field(default=None, gt=0)
    category: Literal["health", "life", "motor", "travel"] | None = None
    conversation_id: str | None = Field(default=None, max_length=64)


WORDING_TOPICS = ("cover", "exclusions", "waiting_periods", "limits", "claims")


class WordingSearchArgs(_Args):
    query: str = Field(min_length=3, max_length=300)
    plan_id: int | None = Field(default=None, gt=0)
    category: Literal["health", "life", "motor", "travel"] | None = None
    topic: Literal["cover", "exclusions", "waiting_periods", "limits", "claims"] | None = None  # one search per topic


# ---------------------------------------------------------------- data minimisation (what reaches agent state)
def _pick(keys: tuple[str, ...]) -> Callable[[Any], Any]:
    def project(data: Any) -> Any:
        if isinstance(data, list):
            return [project(d) for d in data]
        return {k: data.get(k) for k in keys} if isinstance(data, dict) else data

    return project


POLICY_FIELDS = (
    "id",
    "policy_number",
    "user_id",
    "plan_id",
    "plan_name",
    "provider_name",
    "category",
    "sum_insured",
    "term_years",
    "coverage_days",
    "status",
    "start_date",
    "end_date",
)


def _wording(hits: Any) -> list[dict]:
    """Policy wording passages are untrusted text: shortened and labelled so later nodes treat them as data."""
    return [
        {
            "chunk_id": h.get("chunk_id"),
            "document_id": h.get("document_id"),
            "title": h.get("title"),
            "section": h.get("section"),
            "section_type": h.get("section_type"),
            "page_from": h.get("page_from"),
            "page_to": h.get("page_to"),
            "score": h.get("score"),
            "content": (h.get("content") or "")[:800],
            "untrusted": True,
        }
        for h in (hits or [])
    ]


def _my_kyc(data: Any) -> dict:
    """Overall status plus what the customer's KYC page already shows them about the latest submission: document type,
    automatic-check state and the customer-facing check messages (customer-service strips admin-only details)."""
    data = data or {}
    out = {k: data.get(k) for k in ("status", "can_submit", "reason")}
    latest = (data.get("submissions") or [None])[0]
    if isinstance(latest, dict):
        out["latest"] = {
            "doc_type": latest.get("doc_type"),
            "verification_status": latest.get("verification_status"),
            "submitted_at": latest.get("created_at"),
            "checks": [
                {"code": f.get("code"), "severity": f.get("severity"), "message": f.get("message")}
                for f in (latest.get("findings") or [])[:5]
                if isinstance(f, dict)
            ],
        }
    return out


PAYMENT_FIELDS = (
    "id",
    "transaction_ref",
    "policy_id",
    "policy_number",
    "amount",
    "currency",
    "status",
    "activation_status",
    "card_brand",
    "card_last4",
    "created_at",
)
MY_POLICY_FIELDS = (
    "id",
    "policy_number",
    "plan_id",
    "plan_name",
    "provider_name",
    "category",
    "status",
    "sum_insured",
    "premium_amount",
    "term_years",
    "start_date",
    "end_date",
)  # never the insured or nominee names


def _claim_documents(data: Any) -> list[dict]:
    docs = (data or {}).get("documents") if isinstance(data, dict) else data
    return [
        {"doc_type": d.get("doc_type"), "verification_status": d.get("verification_status")}
        for d in (docs or [])
        if isinstance(d, dict)
    ]


def _policy_answer(data: Any) -> dict:
    data = data or {}
    return {
        "answer": data.get("answer"),
        "citations": data.get("citations") or [],
        "refused": bool(data.get("refused")),
        "reason": data.get("reason"),
        "conversation_id": data.get("conversation_id"),
        "message_id": data.get("message_id"),
    }


def _my_claim(data: Any) -> dict:
    out = _pick(
        ("id", "claim_number", "status", "plan_name", "claim_type", "amount_claimed", "amount_approved", "updated_at")
    )(data)
    out["events"] = [
        {"status": e.get("status"), "created_at": e.get("created_at")} for e in (data or {}).get("events", [])
    ]
    return out


# ---------------------------------------------------------------- registry
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    agents: frozenset[str]
    scope: Literal["admin", "owner"]
    service: str
    path: str  # may contain {argument} placeholders
    args_model: type[_Args] = NoArgs
    method: Literal["GET", "POST"] = "GET"
    bound_args: tuple[str, ...] = ()  # arguments that must belong to the case
    project: Callable[[Any], Any] = field(default=lambda data: data)
    body: Callable[[_Args], dict] | None = None
    key_args: tuple[str, ...] = ()  # text arguments that also tell evidence items apart (e.g. the wording topic)

    def evidence_key(self, args: _Args) -> str:
        dumped = args.model_dump()
        values = [str(v) for v in dumped.values() if isinstance(v, int) and not isinstance(v, bool)]
        values += [str(dumped[k]) for k in self.key_args if dumped.get(k)]
        return ":".join([self.name, *values])

    def spec(self) -> dict:
        """OpenAI-style function schema, for a model-driven planner (Azure OpenAI, after gate G2)."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }


def _check_read_only(tool: Tool) -> None:
    if tool.method != "GET" and (tool.service, tool.path) not in READ_ONLY_POSTS:
        raise ValueError(f"tool {tool.name}: only GET routes (and the policy wording search) are allowed")
    exempt = tool.method == "GET" and tool.scope == "owner" and (tool.service, tool.path) in READ_ONLY_OWNER_GETS
    if _decision_route(tool.path) and not exempt:
        raise ValueError(f"tool {tool.name}: decision routes are never available to agents ({tool.path})")
    if tool.scope == "admin" and not tool.path.startswith("/internal/"):
        raise ValueError(f"tool {tool.name}: admin tools use read-only internal endpoints")
    if tool.scope == "owner" and tool.path.startswith("/internal/"):
        raise ValueError(f"tool {tool.name}: customer tools must use public endpoints, which check ownership")


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        _check_read_only(tool)
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def for_agent(self, agent: str) -> list[Tool]:
        return [t for t in self._tools.values() if agent in t.agents]

    def specs(self, agent: str) -> list[dict]:
        return [t.spec() for t in self.for_agent(agent)]


KYC, FRAUD, CLAIM, SUPPORT = "kyc_agent", "fraud_agent", "claim_agent", "support_agent"
FRAUD_FIELDS = (
    "claim_id", "claim_number", "claim_status", "score", "max_score", "band", "signals", "checks", "categories",
    "unavailable", "recommended_actions", "weights_version", "bands", "advisory", "disclaimer",
)  # fmt: skip
REGISTRY_AGENTS = (KYC, FRAUD, CLAIM, SUPPORT)

REGISTRY = ToolRegistry(
    [
        Tool(
            "kyc_submission_summary",
            "Automatic check results for one KYC submission: status, finding codes, review state. No identity data.",
            frozenset({KYC}),
            "admin",
            "customer",
            "/internal/customers/kyc/{submission_id}/summary",
            SubmissionArgs,
            bound_args=("submission_id",),
        ),
        Tool(
            "kyc_assessment",
            "Deterministic, advisory assessment of one KYC submission from its stored checks: note, identity-risk "
            "band, reasons cited to finding codes, missing information and next steps. No identity data.",
            frozenset({KYC}),
            "admin",
            "customer",
            "/internal/customers/kyc/{submission_id}/assessment",
            SubmissionArgs,
            bound_args=("submission_id",),
        ),
        Tool(
            "customer_kyc_status",
            "A customer's overall KYC status only (NOT_SUBMITTED, PENDING, UNDER_REVIEW, VERIFIED, REJECTED).",
            frozenset({KYC, FRAUD, CLAIM}),
            "admin",
            "customer",
            "/internal/customers/{user_id}/kyc",
            UserArgs,
            bound_args=("user_id",),
        ),
        Tool(
            "claim_review_bundle",
            "A claim with its timeline, automatic document findings and claim-level summary.",
            frozenset({CLAIM, FRAUD}),
            "admin",
            "claims",
            "/internal/claims/{claim_id}/review-bundle",
            ClaimArgs,
            bound_args=("claim_id",),
        ),
        Tool(
            "claim_assessment",
            "Deterministic, advisory assessment of one claim from stored checks, the policy record and the plan terms: "
            "policy validity, eligibility, possible exclusions, amounts with the payable-range arithmetic, missing "
            "evidence, inconsistencies and the policy-wording topics to confirm. No names, no document text.",
            frozenset({CLAIM}),
            "admin",
            "claims",
            "/internal/claims/{claim_id}/assessment",
            ClaimArgs,
            bound_args=("claim_id",),
        ),
        Tool(
            "fraud_signals",
            "Deterministic, advisory fraud-risk score for a claim: band, points per signal, reasons, evidence and "
            "suggested checks. Computed by claims-service rules; never shown to customers.",
            frozenset({FRAUD}),
            "admin",
            "claims",
            "/internal/claims/{claim_id}/fraud-signals",
            ClaimArgs,
            bound_args=("claim_id",),
            project=_pick(FRAUD_FIELDS),
        ),
        Tool(
            "policy_details",
            "Coverage facts for a policy: sum insured, dates, status, plan. No insured or nominee names.",
            frozenset({CLAIM, FRAUD}),
            "admin",
            "policy",
            "/internal/policies/{policy_id}",
            PolicyArgs,
            bound_args=("policy_id",),
            project=_pick(POLICY_FIELDS),
        ),
        Tool(
            "policy_wording_search",
            "Search the policy wording (waiting periods, exclusions, limits) and return cited passages.",
            frozenset({CLAIM}),
            "admin",
            "rag",
            "/internal/search",
            WordingSearchArgs,
            method="POST",
            bound_args=("plan_id",),
            project=_wording,
            body=lambda a: {
                "query": a.query,
                "role": "admin",
                "plan_id": a.plan_id,
                "category": a.category,
                "top_n": 4,
            },
            key_args=("topic",),
        ),
        Tool(
            "my_claims",
            "The signed-in customer's own claims and their statuses.",
            frozenset({SUPPORT}),
            "owner",
            "claims",
            "/claims",
            project=_pick(
                (
                    "id",
                    "claim_number",
                    "status",
                    "plan_name",
                    "claim_type",
                    "amount_claimed",
                    "amount_approved",
                    "updated_at",
                )
            ),
        ),
        Tool(
            "my_claim",
            "One of the signed-in customer's claims with its timeline.",
            frozenset({SUPPORT}),
            "owner",
            "claims",
            "/claims/{claim_id}",
            ClaimArgs,
            bound_args=("claim_id",),
            project=_my_claim,
        ),
        Tool(
            "my_kyc",
            "The signed-in customer's own KYC status.",
            frozenset({SUPPORT}),
            "owner",
            "customer",
            "/customers/me/kyc",
            project=_my_kyc,
        ),
        Tool(
            "my_policies",
            "The signed-in customer's own policies.",
            frozenset({SUPPORT}),
            "owner",
            "policy",
            "/policies",
            project=_pick(
                ("id", "policy_number", "plan_id", "plan_name", "category", "status", "start_date", "end_date")
            ),  # fmt: skip
        ),
        Tool(
            "my_policy",
            "One of the signed-in customer's policies: plan, status, dates, sum insured and premium. No names.",
            frozenset({SUPPORT}),
            "owner",
            "policy",
            "/policies/{policy_id}",
            PolicyArgs,
            bound_args=("policy_id",),
            project=_pick(MY_POLICY_FIELDS),
        ),
        Tool(
            "my_payments",
            "The signed-in customer's own payments: reference, amount, status, activation and masked card (last 4).",
            frozenset({SUPPORT}),
            "owner",
            "payment",
            "/payments",
            project=_pick(PAYMENT_FIELDS),
        ),
        Tool(
            "my_support_history",
            "The signed-in customer's own earlier Ask CoverWise chats (topics, claim/policy numbers, outcome; no "
            "message text) and support requests (reference, state, dates; no staff notes), within retention.",
            frozenset({SUPPORT}),
            "owner",
            "agent",
            "/agents/support/history",
        ),
        Tool(
            "my_claim_documents",
            "Document types and check states for one of the signed-in customer's claims (no files, no text).",
            frozenset({SUPPORT}),
            "owner",
            "claims",
            "/claims/{claim_id}/documents",
            ClaimArgs,
            bound_args=("claim_id",),
            project=_claim_documents,
        ),
        Tool(
            "policy_answer",
            "Answer a policy question with the existing CoverWise assistant: retrieval over the policy documents, "
            "citations, grounding, guardrails and the daily AI budget. Refuses when the documents do not answer.",
            frozenset({SUPPORT}),
            "owner",
            "rag",
            "/assistant/chat",
            PolicyAnswerArgs,
            method="POST",
            project=_policy_answer,
            body=lambda a: {
                k: v
                for k, v in {
                    "message": a.question,
                    "conversation_id": a.conversation_id,
                    "plan_id": a.plan_id,
                    "category": a.category,
                    "stream": False,
                }.items()
                if v is not None
            },
        ),
    ]
)


# ---------------------------------------------------------------- case binding
def allowed_refs(state: dict) -> dict[str, set[int]]:
    """Ids the current case may touch: the subject plus ids found in evidence the case already gathered."""
    refs: dict[str, set[int]] = {
        "claim_id": set(),
        "policy_id": set(),
        "user_id": set(),
        "submission_id": set(),
        "plan_id": set(),
    }
    subject = state.get("subject") or {}
    if subject.get("type") == "claim":
        refs["claim_id"].add(subject["id"])
    elif subject.get("type") == "kyc_submission":
        refs["submission_id"].add(subject["id"])
    for item in (state.get("evidence") or {}).values():
        data = item.get("data") if isinstance(item, dict) else None
        source = item.get("source") if isinstance(item, dict) else None
        if source == "claim_review_bundle" and isinstance(data, dict):
            claim = data.get("claim") or {}
            refs["policy_id"].add(claim.get("policy_id"))
            refs["user_id"].add(claim.get("user_id"))
        elif source == "kyc_submission_summary" and isinstance(data, dict):
            refs["user_id"].add(data.get("user_id"))
        elif source == "policy_details" and isinstance(data, dict):
            refs["plan_id"].add(data.get("plan_id"))
        elif source == "my_claims" and isinstance(data, list):
            refs["claim_id"].update(c.get("id") for c in data if isinstance(c, dict))
        elif source == "my_policies" and isinstance(data, list):
            refs["policy_id"].update(p.get("id") for p in data if isinstance(p, dict))
    return {k: {v for v in vals if isinstance(v, int)} for k, vals in refs.items()}


# ---------------------------------------------------------------- transport (monkeypatched in tests)
_user_client = httpx.Client(timeout=httpx.Timeout(10.0))


def transport(method: str, service: str, path: str, *, json=None, token=None, request_id=None, timeout=None):
    """Admin tools: internal token (existing call_service). Owner tools: the customer's own bearer token."""
    if token is None:
        return call_service(method, service, path, json=json, request_id=request_id, timeout=timeout)
    headers = {"Authorization": f"Bearer {token}"}
    if request_id:
        headers["X-Request-ID"] = request_id
    try:
        resp = _user_client.request(
            method, f"{config.service_url(service)}{path}", headers=headers, json=json, timeout=timeout
        )
    except httpx.HTTPError as exc:
        raise ApiError(503, f"The {service} service is unavailable") from exc
    if resp.status_code >= 400:
        raise ApiError(resp.status_code if resp.status_code < 500 else 502, "Upstream request failed")
    return resp.json() if resp.content else None


# ---------------------------------------------------------------- executor
class ToolDenied(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def authorize(call: ToolCall, state: dict, user_token: str | None) -> tuple[Tool, _Args]:
    tool = REGISTRY.get(call.tool)
    if tool is None:
        raise ToolDenied("TOOL_UNKNOWN")
    if call.agent not in tool.agents:
        raise ToolDenied("TOOL_NOT_ALLOWED")
    role = (state.get("actor") or {}).get("role")
    if (tool.scope == "admin" and role != "admin") or (tool.scope == "owner" and role != "customer"):
        raise ToolDenied("ROLE_FORBIDDEN")
    if tool.scope == "owner" and not user_token:
        raise ToolDenied("NO_USER_TOKEN")
    try:
        args = tool.args_model.model_validate(call.args)
    except ValidationError:
        raise ToolDenied("BAD_ARGUMENTS") from None
    refs = allowed_refs(state)
    for name in tool.bound_args:
        value = getattr(args, name)
        if value is not None and value not in refs.get(name, set()):
            raise ToolDenied("OUT_OF_SCOPE")
    return tool, args


def execute(call: ToolCall, state: dict, user_token: str | None = None, request_id: str | None = None):
    """Run one tool call. Returns (ToolResult, evidence {key: EvidenceItem} or {}). Never raises."""
    start = time.monotonic()

    call_key = None

    def result(ok: bool, error: str | None = None, key: str | None = None) -> dict:
        return ToolResult(
            call_id=call.id,
            agent=call.agent,
            tool=call.tool,
            ok=ok,
            error=error,
            evidence_key=key,
            call_key=call_key,
            duration_ms=int((time.monotonic() - start) * 1000),
        ).model_dump()

    try:
        tool, args = authorize(call, state, user_token)
    except ToolDenied as denied:
        logger.warning("tool_denied", extra={"tool": call.tool, "agent": call.agent, "code": denied.code})
        return result(False, denied.code), {}
    call_key = tool.evidence_key(args)
    path = tool.path.format(**args.model_dump())
    try:
        data = transport(
            tool.method,
            tool.service,
            path,
            json=tool.body(args) if tool.body else None,
            token=user_token if tool.scope == "owner" else None,
            request_id=request_id,
            timeout=settings.tool_timeout_seconds(),
        )
    except ApiError as exc:
        code = "UPSTREAM_UNAVAILABLE" if exc.status_code in (502, 503) else f"UPSTREAM_{exc.status_code}"
        logger.warning("tool_failed", extra={"tool": tool.name, "code": code})
        return result(False, code), {}
    except Exception as exc:  # noqa: BLE001 - a tool failure must route to a person, never crash the run
        logger.warning("tool_failed", extra={"tool": tool.name, "error": type(exc).__name__})
        return result(False, "TOOL_ERROR"), {}
    key = tool.evidence_key(args)
    item = EvidenceItem(source=tool.name, ref=key, fetched_at=time.time(), data=tool.project(data))
    return result(True, key=key), {key: item.model_dump()}


def key_for(tool_name: str, args: dict) -> str | None:
    """The evidence key a call would produce, or None if the arguments are not valid for the tool."""
    tool = REGISTRY.get(tool_name)
    try:
        return tool.evidence_key(tool.args_model.model_validate(args)) if tool else None
    except ValidationError:
        return None
