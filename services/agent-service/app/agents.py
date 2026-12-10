"""The four CoverWise agents: what each one plans (tool calls) and what it contributes to the shared state.

Every agent runs a plan -> tool call -> observe loop over its allow-listed, read-only tools and writes cited evidence
to the shared state. P1 adds the Fraud agent's deterministic score, explanation and escalation (app/fraud.py), P2 the
KYC note (app/kyc.py) and P3 the claim assessment (app/claim.py); support answers (P4) follow. Nothing here can change
a claim, a KYC record, a policy or a payment.

Planners are deterministic (no LLM): with AI_PROVIDER=fake, and later as the guard rail around a model-driven planner,
each step is (tool, arguments derived from evidence, reason). Arguments come only from the case subject and
evidence already gathered, and the executor re-checks every call (tools.authorize).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from . import tools
from .state import CaseKind, ToolCall, new_id
from .tools import CLAIM, FRAUD, KYC, SUPPORT

ADVISORY_NOTE = "AI suggestion for a person to review. It does not approve, reject or verify anything."
P0_NOTE = "This draft summarises the cited evidence."
CLAIM_NOTE = (
    "The claim assessment is advisory: the agent never approves, rejects or pays a claim, and every coverage "
    "statement cites the policy record, the stored checks or the policy wording."
)
KYC_NOTE = "The KYC note is advisory: the agent never verifies or rejects KYC; customers never see it."
FRAUD_NOTE = "Fraud indicators are advisory: they never approve, reject or delay a claim and customers never see them."


def evidence(state: dict, source: str):
    """Data of the first evidence item from `source` (a tool name), or None."""
    for item in (state.get("evidence") or {}).values():
        if item.get("source") == source:
            return item.get("data")
    return None


def evidence_key(state: dict, source: str) -> str | None:
    for key, item in (state.get("evidence") or {}).items():
        if item.get("source") == source:
            return key
    return None


def attempted(state: dict, agent: str, tool: str) -> bool:
    """A step is done if this agent already tried it, or if another agent already gathered that evidence (shared
    state: the Fraud agent reuses the Claim agent's bundle instead of fetching it again)."""
    tried = any(r.get("agent") == agent and r.get("tool") == tool for r in state.get("tool_results") or [])
    return tried or evidence(state, tool) is not None


@dataclass(frozen=True)
class Step:
    tool: str
    args: Callable[[dict], dict | None]  # None = not resolvable yet (needs other evidence first)
    reason: str
    keyed: bool = False  # the same tool runs once per evidence key (e.g. one wording search per topic)


def _subject_id(state: dict) -> int:
    return state["subject"]["id"]


def _claim(state: dict) -> dict:
    return (evidence(state, "claim_review_bundle") or {}).get("claim") or {}


def _needs(value, **kwargs) -> dict | None:
    return kwargs if value else None


PLAYBOOKS: dict[str, list[Step]] = {
    KYC: [
        Step("kyc_submission_summary", lambda s: {"submission_id": _subject_id(s)}, "Read the automatic check results"),
        Step(
            "kyc_assessment",
            lambda s: {"submission_id": _subject_id(s)},
            "Get the deterministic KYC assessment (validity, mismatches, expiry, duplicate identity, missing data)",
        ),
    ],
    CLAIM: [
        Step(
            "claim_review_bundle",
            lambda s: {"claim_id": _subject_id(s)},
            "Read the claim, timeline and document checks",
        ),
        Step(
            "claim_assessment",
            lambda s: {"claim_id": _subject_id(s)},
            "Get the deterministic claim assessment (policy validity, eligibility, exclusions, amounts, evidence)",
        ),
        Step(
            "policy_details",
            lambda s: _needs(_claim(s).get("policy_id"), policy_id=_claim(s).get("policy_id")),
            "Read the policy's coverage facts",
        ),
        Step(
            "customer_kyc_status",
            lambda s: _needs(_claim(s).get("user_id"), user_id=_claim(s).get("user_id")),
            "Check the customer's KYC status",
        ),
    ],
    FRAUD: [
        Step("claim_review_bundle", lambda s: {"claim_id": _subject_id(s)}, "Read the claim and its document findings"),
        Step(
            "fraud_signals",
            lambda s: _needs(_claim(s).get("id"), claim_id=_claim(s).get("id")),
            "Get the deterministic fraud-risk score for the claim (documents, timing, history, amounts, identity)",
        ),
    ],
}


def wording_steps(state: dict) -> list[Step]:
    """One policy-wording search per topic the claim assessment asks to confirm (waiting periods, exclusions, ...).
    Needs the policy (plan id, category) and the assessment first."""
    policy, assessment = evidence(state, "policy_details"), evidence(state, "claim_assessment")
    if not isinstance(policy, dict) or not isinstance(assessment, dict) or not policy.get("plan_id"):
        return []
    steps = []
    for topic in assessment.get("wording_topics") or []:
        if not isinstance(topic, dict) or topic.get("topic") not in tools.WORDING_TOPICS:
            continue
        args = {
            "query": str(topic.get("query") or topic["topic"])[:300],
            "plan_id": policy["plan_id"],
            "category": policy.get("category"),
            "topic": topic["topic"],
        }
        steps.append(
            Step(
                "policy_wording_search",
                lambda s, a=args: a,
                f"Find the policy wording on {topic['topic'].replace('_', ' ')}",
                keyed=True,
            )
        )
    return steps


def _done(state: dict, agent: str, step: Step, args: dict) -> bool:
    if not step.keyed:
        return attempted(state, agent, step.tool)
    key = tools.key_for(step.tool, args)
    tried = any(r.get("agent") == agent and r.get("call_key") == key for r in state.get("tool_results") or [])
    return tried or key in (state.get("evidence") or {})


def plan(agent: str, state: dict) -> list[dict]:
    """Next tool calls for `agent`: every step not yet done whose arguments can be resolved now. [] = finished."""
    if agent == SUPPORT:
        steps = support_steps(state)
    else:
        steps = PLAYBOOKS[agent] + (wording_steps(state) if agent == CLAIM else [])
    calls = []
    for step in steps:
        if not step.keyed and attempted(state, agent, step.tool):
            continue
        args = step.args(state)
        if args is None or _done(state, agent, step, args):
            continue
        calls.append(ToolCall(id=new_id(), agent=agent, tool=step.tool, args=args, reason=step.reason))
    return [c.model_dump() for c in calls]


# ---------------------------------------------------------------- customer support (intent -> owner-scoped tools)
CLAIM_NUMBER = re.compile(r"\bCLM-\d{4}-[0-9A-F]{6}\b", re.I)  # claims-service format, e.g. CLM-2612-1A2B3C
INTENTS = {
    "claim_status": re.compile(r"\bclaims?\b", re.I),
    "kyc_status": re.compile(r"\b(kyc|identity|id proof|verification)\b", re.I),
    "policy_status": re.compile(r"\b(polic(y|ies)|cover(age)?|renew(al)?)\b", re.I),
}


def intents(message: str | None) -> list[str]:
    return [name for name, pattern in INTENTS.items() if pattern.search(message or "")]


def _claim_mentioned(state: dict) -> dict | None:
    claims = evidence(state, "my_claims")
    if not isinstance(claims, list) or not claims:
        return None
    match = CLAIM_NUMBER.search(state.get("message") or "")
    if match:
        chosen = next((c for c in claims if c.get("claim_number", "").upper() == match.group(0).upper()), None)
    else:
        chosen = claims[0] if len(claims) == 1 else None
    return {"claim_id": chosen["id"]} if chosen else None


def support_steps(state: dict) -> list[Step]:
    found = intents(state.get("message"))
    steps = []
    if "claim_status" in found:
        steps += [
            Step("my_claims", lambda s: {}, "List the customer's own claims"),
            Step("my_claim", _claim_mentioned, "Open the claim the customer asked about"),
        ]
    if "kyc_status" in found:
        steps.append(Step("my_kyc", lambda s: {}, "Read the customer's own KYC status"))
    if "policy_status" in found:
        steps.append(Step("my_policies", lambda s: {}, "List the customer's own policies"))
    return steps


def support_reply(state: dict) -> dict:
    """Customer-safe answer from the customer's own records only (no admin findings, no fraud data)."""
    lines, cards = [], []
    claim = evidence(state, "my_claim")
    claims = evidence(state, "my_claims")
    if isinstance(claim, dict) and claim.get("claim_number"):
        lines.append(f"Your claim {claim['claim_number']} is {claim['status'].replace('_', ' ').lower()}.")
        cards.append(
            {"type": "claim", "id": claim.get("id"), "label": claim["claim_number"], "status": claim["status"]}
        )
    elif isinstance(claims, list):
        if claims:
            lines.append(f"You have {len(claims)} claim(s). Tell me the claim number to see its timeline.")
            cards += [
                {"type": "claim", "id": c.get("id"), "label": c.get("claim_number"), "status": c.get("status")}
                for c in claims[:5]
            ]
        else:
            lines.append("You have no claims yet.")
    kyc = evidence(state, "my_kyc")
    if isinstance(kyc, dict) and kyc.get("status"):
        lines.append(f"Your KYC status is {kyc['status'].replace('_', ' ').lower()}.")
        cards.append({"type": "kyc", "label": "KYC", "status": kyc["status"]})
    policies = evidence(state, "my_policies")
    if isinstance(policies, list):
        active = [p for p in policies if p.get("status") == "ACTIVE"]
        lines.append(
            f"You have {len(active)} active polic{'y' if len(active) == 1 else 'ies'}."
            if policies
            else "You have no policies yet."
        )
        cards += [
            {"type": "policy", "id": p.get("id"), "label": p.get("policy_number"), "status": p.get("status")}
            for p in policies[:5]
        ]
    if any(not r.get("ok") for r in state.get("tool_results") or []):
        lines.append("Some details are not available right now. Please try again later.")
    if not lines:
        lines.append(
            "I can tell you the status of your claims, KYC and policies. For questions about what a policy "
            "covers, ask the policy assistant."
        )
    return {"text": " ".join(lines), "cards": cards}


# ---------------------------------------------------------------- admin contributions
def kyc_findings(state: dict) -> list[dict]:
    summary = evidence(state, "kyc_submission_summary") or {}
    key = evidence_key(state, "kyc_submission_summary")
    return [
        {
            "id": new_id(),
            "agent": KYC,
            "code": f.get("code"),
            "severity": f.get("severity"),
            "message": f.get("message"),
            "evidence": key,
        }
        for f in summary.get("findings") or []
    ]


def claim_findings(state: dict) -> list[dict]:
    bundle = evidence(state, "claim_review_bundle") or {}
    key = evidence_key(state, "claim_review_bundle")
    out = []
    for doc in bundle.get("documents") or []:
        for f in doc.get("findings") or []:
            out.append(
                {
                    "id": new_id(),
                    "agent": CLAIM,
                    "code": f.get("code"),
                    "severity": f.get("severity"),
                    "message": f.get("message"),
                    "evidence": key,
                    "document_id": doc.get("id"),
                }
            )
    for note in (bundle.get("summary") or {}).get("notes") or []:
        out.append(
            {
                "id": new_id(),
                "agent": CLAIM,
                "code": "CLAIM_SUMMARY",
                "severity": "review",
                "message": note,
                "evidence": key,
            }
        )
    return out


def _money(value) -> str:
    return f"₹{value:,.0f}" if isinstance(value, int | float) else "unknown"


def draft(state: dict) -> dict:
    """Evidence summary for the human reviewer. Every point names the evidence it comes from."""
    kind = state.get("case_kind")
    points = []
    if kind in (CaseKind.CLAIM_REVIEW, CaseKind.FRAUD_SCREEN):
        bundle = evidence(state, "claim_review_bundle")
        bkey = evidence_key(state, "claim_review_bundle")
        if bundle:
            claim, summary = bundle.get("claim") or {}, bundle.get("summary") or {}
            points.append(
                {
                    "text": f"Claim {claim.get('claim_number')} ({claim.get('claim_type')}) for "
                    f"{_money(claim.get('amount_claimed'))}, status {claim.get('status')}.",
                    "evidence": bkey,
                }
            )
            points.append(
                {
                    "text": f"Documents: {summary.get('documents', 0)}; automatic checks overall: "
                    f"{summary.get('overall')}.",
                    "evidence": bkey,
                }
            )
        policy = evidence(state, "policy_details")
        if policy:
            points.append(
                {
                    "text": f"Policy {policy.get('policy_number')} is {policy.get('status')}, sum insured "
                    f"{_money(policy.get('sum_insured'))}, {policy.get('start_date')} to "
                    f"{policy.get('end_date')}.",
                    "evidence": evidence_key(state, "policy_details"),
                }
            )
    claim = state.get("claim") or {}
    if kind == CaseKind.CLAIM_REVIEW:
        points[:0] = claim_points(claim)  # the assessment first, then the evidence summary
    kyc = state.get("kyc") or {}
    if kind == CaseKind.KYC_REVIEW and kyc.get("status") == "ASSESSED":
        points.append(
            {
                "text": f"AI KYC note (advisory): {kyc['note']}, identity risk {kyc_band_text(kyc)}, "
                f"{len(kyc.get('reasons') or [])} finding(s)"
                + (" - flagged for priority review." if kyc.get("priority") == "HIGH" else "."),
                "evidence": kyc.get("evidence"),
            }
        )
        points += [{"text": f"{r['code']}: {r['reason']}", "evidence": kyc.get("evidence")} for r in kyc["reasons"]]
        if kyc.get("band") == "NOT_CHECKED":
            reasons = "; ".join(kyc.get("identity_reasons") or [])
            points.append({"text": f"Identity check: {reasons}.", "evidence": kyc.get("evidence")})
        if kyc.get("missing_information"):
            points.append(
                {"text": "Missing: " + ", ".join(kyc["missing_information"]) + ".", "evidence": kyc.get("evidence")}
            )
    elif kind == CaseKind.KYC_REVIEW and kyc.get("status") in ("CHECKS_PENDING", "MANUAL_CHECK", "UNAVAILABLE"):
        points.append({"text": kyc["recommended_actions"][0], "evidence": kyc.get("evidence")})
    if kind == CaseKind.KYC_REVIEW:
        summary = evidence(state, "kyc_submission_summary")
        if summary:
            codes = [f.get("code") for f in summary.get("findings") or []] or ["none"]
            points.append(
                {
                    "text": f"{summary.get('doc_type')} submission, automatic checks: "
                    f"{summary.get('verification_status')}; findings: {', '.join(codes)}.",
                    "evidence": evidence_key(state, "kyc_submission_summary"),
                }
            )
    fraud = state.get("fraud") or {}
    if fraud.get("status") == "SCORED":
        points.append(
            {
                "text": f"Fraud risk (advisory): {fraud['band']}, score {fraud['score']} of "
                f"{fraud.get('max_score', 100)}, {len(fraud.get('signals') or [])} signal(s)"
                + (" - flagged for priority review." if fraud.get("escalated") else "."),
                "evidence": fraud.get("evidence"),
            }
        )
        key = fraud.get("evidence")
        points += [{"text": f"{s['title']}: {s['reason']}", "evidence": key} for s in fraud["signals"]]
    elif fraud.get("status") == "UNAVAILABLE":
        points.append({"text": "Fraud risk score unavailable; review manually.", "evidence": None})
    kyc_status = evidence(state, "customer_kyc_status")
    if kyc_status:
        points.append(
            {
                "text": f"Customer KYC status: {kyc_status.get('status')}.",
                "evidence": evidence_key(state, "customer_kyc_status"),
            }
        )
    failed = sorted({f"{r['tool']}: {r['error']}" for r in state.get("tool_results") or [] if not r.get("ok")})
    return {
        "type": "evidence_summary",
        "advisory": True,
        "recommendation": None,
        "points": points,
        "findings": len(state.get("findings") or []),
        "fraud": {
            "status": fraud.get("status"),
            "band": fraud.get("band"),
            "score": fraud.get("score"),
            "escalated": bool(fraud.get("escalated")),
        }
        if fraud
        else None,
        "kyc": {
            "status": kyc.get("status"),
            "note": kyc.get("note"),
            "band": kyc.get("band"),
            "missing_information": kyc.get("missing_information") or [],
        }
        if kyc
        else None,
        "claim": {
            "status": claim.get("status"),
            "suggestion": claim.get("suggestion"),
            "rules_suggestion": claim.get("rules_suggestion"),
            "payable_range": claim.get("payable_range"),
            "missing_evidence": claim.get("missing_evidence") or [],
            "inconsistencies": claim.get("inconsistencies") or [],
            "citations": len(claim.get("citations") or []),
            "quality_gate": [g["rule"] for g in claim.get("quality_gate") or []],
        }
        if claim
        else None,
        "priority": "HIGH"
        if "HIGH" in (fraud.get("priority"), kyc.get("priority"), claim.get("priority"))
        else "NORMAL",
        "next_steps": list(
            dict.fromkeys(
                list(claim.get("recommended_actions") or [])
                + list(fraud.get("recommended_actions") or [])
                + list(kyc.get("recommended_actions") or [])
            )
        ),
        "unavailable": failed,
        "notes": [ADVISORY_NOTE]
        + ([CLAIM_NOTE] if claim else [])
        + ([FRAUD_NOTE] if fraud else [])
        + ([KYC_NOTE] if kyc else [])
        + ([] if claim or kyc else [P0_NOTE]),
    }


SUGGESTION_WORDS = {
    "LIKELY_PAYABLE": "looks payable",
    "NEEDS_INFORMATION": "needs more information",
    "LIKELY_NOT_PAYABLE": "looks not payable",
}


def claim_points(claim: dict) -> list[dict]:
    """Draft points of the claim assessment. Each cites the assessment and, where it has one, the policy wording."""
    key = claim.get("evidence")
    status = claim.get("status")
    if status in ("DOCUMENTS_PENDING", "UNAVAILABLE"):
        return [{"text": (claim.get("recommended_actions") or ["Review the claim manually."])[0], "evidence": key}]
    if status != "ASSESSED":
        return []
    rng = claim.get("payable_range") or {}
    low, high = rng.get("low"), rng.get("high")
    amount = _money(high) if low == high else f"{_money(low)} to {_money(high)}"
    points = [
        {
            "text": f"AI claim assessment (advisory): {SUGGESTION_WORDS[claim['suggestion']]}; if admissible, "
            f"payable {amount}.",
            "evidence": key,
        }
    ]
    for r in claim.get("reasons") or []:
        if r.get("effect") == "info":
            continue
        cite = (r.get("citations") or [None])[0]
        points.append(
            {"text": f"{r['code']}: {r['reason']}", "evidence": key, "citation": cite["ref"] if cite else None}
        )
    for g in claim.get("quality_gate") or []:
        points.append({"text": f"Quality gate: {g['reason']}", "evidence": key})
    if claim.get("missing_evidence"):
        points.append({"text": "Missing evidence: " + ", ".join(claim["missing_evidence"]) + ".", "evidence": key})
    cover = next((c for c in claim.get("citations") or [] if c.get("topic") == "cover"), None)
    if cover:
        points.append(
            {
                "text": f"Cover confirmed in the policy wording: {cover['title']}, {cover['section']}.",
                "evidence": key,
                "citation": cover["ref"],
            }
        )
    return points


def kyc_band_text(kyc: dict) -> str:
    """NOT_CHECKED reads as what it is: the ID number was never compared with other accounts."""
    if kyc.get("band") == "NOT_CHECKED":
        return "not checked, because the ID number could not be read"
    return str(kyc.get("band"))
