"""Deterministic, advisory claim assessment for the admin (P3 Claim Assessment Agent). Version: ``RULES_VERSION``.

Built only from data CoverWise already holds: the claim, its stored document check results (verification.py, never
re-run), the claim-level summary, the policy record (policy-service) and the plan's published terms (catalog). No AI,
no network inside this module, no randomness: the same inputs always give the same result. It never changes a claim,
a document, a policy or a payment; a person decides with the existing ``POST /claims/{id}/review``.

What it checks (rule codes in RULES below):
- policy validity: incident inside the policy period, policy in force;
- coverage and eligibility: claim type fits the policy category, the health initial waiting period (30 days except
  accidents), treatment that may pre-date the cover, the life suicide-exclusion window;
- exclusions: the customer's description mentions something the plan excludes. The description is untrusted text, so
  a match can only ask for information; it can never make a claim look more payable or less payable on its own;
- amounts: sum insured, billed total, co-payment, motor deductible;
- evidence: required documents per claim type, unreadable or rejected documents, document inconsistencies, late
  submission.

Outputs
- status:     ASSESSED, or DOCUMENTS_PENDING (document checks still running; no suggestion yet).
- suggestion: LIKELY_PAYABLE      - nothing to follow up;
              NEEDS_INFORMATION   - missing evidence, an inconsistency or something to confirm;
              LIKELY_NOT_PAYABLE  - a hard rule fails (incident outside the policy period, initial waiting period).
              Advisory only. The agent-service quality gate can lower it to NEEDS_INFORMATION (uncited wording,
              high fraud risk); nothing can raise it.
- payable_range: what could be paid IF the claim is admissible, with each arithmetic step (claimed, sum insured cap,
              billed cap, co-payment, deductible). A suggestion for the reviewer, never an approved amount.
- reasons (one per finding, with evidence and the policy-wording topic that should confirm it), missing_evidence,
  inconsistencies, recommended_actions and wording_topics (what the agent should look up in the policy wording).
"""

from __future__ import annotations

import re
from datetime import date, datetime

RULES_VERSION = "claim-v1"
SUGGESTIONS = ("LIKELY_PAYABLE", "NEEDS_INFORMATION", "LIKELY_NOT_PAYABLE")
DISCLAIMER = (
    "Advisory assessment from stored checks and the policy record. It does not approve, reject or pay anything: "
    "decide on the evidence with the existing claim review."
)
BILL_TYPES = ("invoice", "hospital_bill", "repair_estimate")
INITIAL_WAITING_DAYS = 30
LIFE_SUICIDE_WINDOW_DAYS = 365
MOTOR_DEDUCTIBLE = 1000.0
# Days from the incident to the claim before it counts as late (policy wordings: 30 days for health and travel
# reimbursement, 90 days for a life claim; motor accidents must be reported within 24 hours, so 7 days is lenient).
LATE_AFTER_DAYS = {"health": 30, "travel": 30, "life": 90, "motor": 7}
CLAIM_TYPES_FOR = {
    "health": {"hospitalization", "accident", "medical", "other"},
    "life": {"death", "other"},
    "motor": {"accident", "theft", "other"},
    "travel": {"medical", "trip_cancellation", "baggage_loss", "accident", "other"},
}
# Required supporting documents per (category, claim type): label -> accepted document types.
REQUIRED_DOCS: dict[tuple[str, str], dict[str, tuple[str, ...]]] = {
    ("health", "hospitalization"): {
        "hospital bill": ("hospital_bill", "invoice"),
        "discharge summary": ("discharge_summary",),
    },
    ("health", "medical"): {"medical bill": ("invoice", "hospital_bill"), "prescription": ("prescription",)},
    ("health", "accident"): {"hospital bill": ("hospital_bill", "invoice")},
    ("motor", "accident"): {"repair estimate or bill": ("repair_estimate", "invoice")},
    ("motor", "theft"): {"police report (FIR)": ("police_report",)},
    ("life", "death"): {"death certificate (uploaded as 'other')": ("other",)},
    ("travel", "medical"): {"medical bill": ("invoice", "hospital_bill")},
    ("travel", "trip_cancellation"): {"cancellation invoice or receipt": ("invoice", "other")},
    ("travel", "baggage_loss"): {"airline or police report": ("police_report", "other")},
    ("travel", "accident"): {"medical bill": ("invoice", "hospital_bill")},
}
# Exclusion concepts: (words in the customer's description, words in the plan's exclusions). Both must match.
EXCLUSION_CONCEPTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "cosmetic treatment": (("cosmetic", "aesthetic", "plastic surgery"), ("cosmetic",)),
    "self-inflicted injury": (
        ("self-inflicted", "self inflicted", "self harm", "self-harm", "suicide"),
        ("self-inflicted", "suicide"),
    ),
    "dental treatment": (("dental", "tooth", "teeth"), ("dental",)),
    "infertility treatment": (("infertility", "ivf"), ("infertility",)),
    "experimental treatment": (("experimental",), ("experimental",)),
    "hearing aids or spectacles": (("hearing aid", "spectacles", "contact lens"), ("hearing aids", "spectacles")),
    "driving under the influence": (("drunk", "alcohol", "intoxicated", "under the influence"), ("drunk", "alcohol")),
    "driving without a licence": (
        ("without licence", "without license", "no licence", "no license", "unlicensed"),
        ("licence",),
    ),
    "racing or speed testing": (("racing", "speed test"), ("racing",)),
    "commercial use": (("commercial use", "taxi", "ride-hailing", "ride hailing"), ("commercial use",)),
    "wear and tear or breakdown": (
        ("wear and tear", "mechanical breakdown", "electrical breakdown", "engine seized"),
        ("wear and tear", "breakdown"),
    ),
    "adventure or hazardous sports": (
        ("adventure", "bungee", "skydiving", "paragliding", "scuba"),
        ("adventure sports", "hazardous sports"),
    ),
    "pregnancy": (("pregnant", "pregnancy", "maternity", "childbirth"), ("pregnancy",)),
    "war or riots": (("war", "riot", "riots", "terror attack"), ("war",)),
    "travel against medical advice": (
        ("against medical advice", "against doctor's advice"),
        ("against medical advice",),
    ),
    "pre-existing condition": (
        ("pre-existing", "preexisting", "chronic", "since childhood", "long-standing"),
        ("pre-existing",),
    ),
    "unattended baggage": (("unattended", "left my bag", "left the bag"), ("unattended baggage",)),
}
# Exclusions every policy wording of a category adds to the plan's own list (see the published policy wordings).
STANDARD_EXCLUSIONS = {
    "health": ("Treatment outside India", "Injuries from war, riots or nuclear risks"),
    "motor": (
        "Damage while driving under the influence of alcohol or drugs",
        "Normal wear and tear and mechanical breakdown",
    ),
    "travel": ("Travel to countries under a government travel advisory", "Losses from unattended baggage"),
    "life": ("Suicide within 12 months of the policy start date",),
}
# Policy-wording topics the agent looks up (rag-service search), with the query and the section words a cited
# passage must have to count as confirming that topic.
WORDING_TOPICS = {
    "cover": ("what is covered sum insured benefits", ("covered", "benefit", "sum assured", "about this policy")),
    "exclusions": ("exclusions what is not covered", ("exclusion",)),
    "waiting_periods": ("waiting periods initial waiting period pre-existing diseases", ("waiting period",)),
    "limits": ("co-payment limits deductible", ("co-payment", "limit", "deductible")),
    "claims": ("how to make a claim documents time limit", ("claim",)),
}

# code -> (category, effect, admin-facing reason, next step, wording topic or None)
# effect: "not_payable" (hard rule), "information" (something to obtain or confirm), "amount" (changes the payable
# range only), "info" (context).
RULES: dict[str, tuple[str, str, str, str, str | None]] = {
    "POLICY_UNAVAILABLE": (
        "policy",
        "information",
        "The policy record could not be read, so cover and dates are unconfirmed.",
        "Open the policy and confirm it was in force on the incident date.",
        None,
    ),
    "INCIDENT_BEFORE_POLICY_START": (
        "policy",
        "not_payable",
        "The incident happened before the policy started.",
        "Confirm the incident date with the customer and the documents.",
        None,
    ),
    "INCIDENT_AFTER_POLICY_END": (
        "policy",
        "not_payable",
        "The incident happened after the policy ended.",
        "Confirm the incident date and whether a renewal covers it.",
        None,
    ),
    "POLICY_NOT_IN_FORCE": (
        "policy",
        "information",
        "The policy is not active (status {status}).",
        "Confirm the policy was in force on the incident date before deciding.",
        None,
    ),
    "CLAIM_TYPE_NOT_COVERED": (
        "coverage",
        "information",
        "A {claim_type} claim is unusual for a {category} policy.",
        "Check the policy wording covers this kind of claim.",
        "cover",
    ),
    "INITIAL_WAITING_PERIOD": (
        "eligibility",
        "not_payable",
        "The incident is {days} day(s) after the policy start, inside the {limit}-day initial "
        "waiting period, and is not an accident.",
        "Confirm the illness began after the waiting period; otherwise it is not covered.",
        "waiting_periods",
    ),
    "TREATMENT_BEFORE_COVER": (
        "eligibility",
        "information",
        "A document is dated before the policy started: the condition may pre-date the cover.",
        "Check for a pre-existing condition and its waiting period before deciding.",
        "waiting_periods",
    ),
    "EARLY_DEATH_CLAIM": (
        "eligibility",
        "information",
        "The death is within 12 months of the policy start, the suicide-exclusion window.",
        "Read the cause of death on the death certificate before deciding.",
        "exclusions",
    ),
    "POSSIBLE_EXCLUSION": (
        "exclusions",
        "information",
        "The description mentions {concept}, which the plan excludes.",
        "Read the documents to confirm whether the exclusion applies.",
        "exclusions",
    ),
    "AMOUNT_ABOVE_SUM_INSURED": (
        "amounts",
        "amount",
        "The claimed amount is above the sum insured.",
        "No more than the sum insured can be paid.",
        "cover",
    ),
    "CLAIM_EXCEEDS_BILLED": (
        "amounts",
        "information",
        "The claimed amount is more than the billed documents total.",
        "Ask for bills that cover the difference, or settle up to the billed amount.",
        None,
    ),
    "BILL_AMOUNT_UNREAD": (
        "amounts",
        "information",
        "No bill amount could be read, so the payable amount is unconfirmed.",
        "Read the bill totals on the documents.",
        None,
    ),
    "CO_PAYMENT": (
        "amounts",
        "amount",
        "The plan has a {copay} co-payment on each admissible claim.",
        "Apply the co-payment to the settled amount.",
        "limits",
    ),
    "CONDITIONAL_CO_PAYMENT": (
        "amounts",
        "information",
        "The plan has a conditional co-payment ({copay}).",
        "Check whether the condition applies to the insured person.",
        "limits",
    ),
    "MOTOR_DEDUCTIBLE": (
        "amounts",
        "amount",
        "A compulsory deductible of Rs. 1,000 applies to each own-damage claim.",
        "Deduct it from the settled amount.",
        "limits",
    ),
    "NO_DOCUMENTS": (
        "evidence",
        "information",
        "No supporting documents were uploaded.",
        "Ask the customer for the documents listed in the policy wording.",
        "claims",
    ),
    "MISSING_REQUIRED_DOCUMENT": (
        "evidence",
        "information",
        "A required document is missing: {label}.",
        "Ask the customer for the {label}.",
        "claims",
    ),
    "DOCUMENT_UNREADABLE": (
        "evidence",
        "information",
        "A document could not be read automatically ({finding}).",
        "Read document #{doc} by hand.",
        None,
    ),
    "DOCUMENT_REJECTED": (
        "evidence",
        "information",
        "A reviewer rejected document #{doc}.",
        "Ask for a replacement document before deciding.",
        None,
    ),
    "DOCUMENT_INCONSISTENT": (
        "inconsistency",
        "information",
        "{message}",
        "Check document #{doc} against the claim before deciding.",
        None,
    ),
    "LATE_SUBMISSION": (
        "evidence",
        "information",
        "The claim was made {days} day(s) after the incident; the policy expects {limit} days.",
        "Ask the customer why the claim was late; a reasonable delay can be accepted.",
        "claims",
    ),
    "ALREADY_DECIDED": (
        "context",
        "info",
        "The claim has already been decided ({status}).",
        "No action needed; the assessment is for comparison only.",
        None,
    ),
}
# Flagged document findings (verification.py codes) that are inconsistencies, with a neutral message (no names).
INCONSISTENT_FINDINGS = {
    "NAME_MISMATCH": "The name on a document does not match the insured person.",
    "DATE_BEFORE_INCIDENT": "A document is dated before the incident.",
    "FUTURE_DATE": "A document is dated in the future.",
    "DUPLICATE_FILE": "The same document file was used in another claim.",
    "DUPLICATE_INVOICE": "The same invoice number appears in another claim.",
    "AMOUNT_ABOVE_SUM_INSURED": "A billed amount is above the sum insured.",
}
UNREADABLE_FINDINGS = ("NO_TEXT", "CHECK_FAILED")
SUGGESTION_ACTIONS = {
    "LIKELY_PAYABLE": "The checks found nothing to follow up; confirm the documents and the amount before deciding.",
    "NEEDS_INFORMATION": "Obtain or confirm each listed item before deciding.",
    "LIKELY_NOT_PAYABLE": "A hard rule fails: confirm it on the documents and the policy before deciding.",
}
PENDING_ACTION = "Document checks are still running: prepare the AI assessment again once they finish."
ADVISORY_ACTION = "This assessment is advisory: decide on the evidence with the existing claim review."


def _date(value) -> date | None:
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text) for w in words)


def _percent(value) -> tuple[float | None, bool]:
    """'20%' -> (0.2, False); '10% above 60' -> (0.1, True: conditional); '0%' or missing -> (None, False)."""
    match = re.match(r"\s*(\d{1,2}(?:\.\d+)?)\s*%\s*(.*)$", str(value or ""))
    if not match or float(match.group(1)) == 0:
        return None, False
    return float(match.group(1)) / 100, bool(match.group(2).strip())


def _reason(code: str, evidence: list[dict], **fields) -> dict:
    category, effect, reason, next_step, topic = RULES[code]
    return {
        "code": code,
        "category": category,
        "effect": effect,
        "reason": reason.format(**fields),
        "next_step": next_step.format(**fields),
        "wording_topic": topic,
        "evidence": evidence,
    }


def _policy_reasons(claim: dict, policy: dict | None, incident: date | None) -> list[dict]:
    if not policy:
        return [
            _reason("POLICY_UNAVAILABLE", [{"type": "policy", "ref": claim.get("policy_id"), "detail": "unavailable"}])
        ]
    ev = [{"type": "policy", "ref": policy.get("policy_number"), "detail": "policy period and status"}]
    start, end = _date(policy.get("start_date")), _date(policy.get("end_date"))
    out = []
    if incident and start and incident < start:
        out.append(_reason("INCIDENT_BEFORE_POLICY_START", ev))
    elif incident and end and incident > end:
        out.append(_reason("INCIDENT_AFTER_POLICY_END", ev))
    if policy.get("status") not in ("ACTIVE", "EXPIRED"):  # an expired policy can still cover an earlier incident
        out.append(_reason("POLICY_NOT_IN_FORCE", ev, status=policy.get("status")))
    return out


def _eligibility_reasons(claim: dict, policy: dict | None, documents: list[dict], incident: date | None) -> list[dict]:
    category, claim_type = claim.get("category"), claim.get("claim_type")
    cref = [{"type": "claim", "ref": claim.get("claim_number"), "detail": "claim type and incident date"}]
    out = []
    if claim_type not in CLAIM_TYPES_FOR.get(category, {claim_type}):
        out.append(_reason("CLAIM_TYPE_NOT_COVERED", cref, claim_type=claim_type, category=category))
    start = _date((policy or {}).get("start_date"))
    if start and incident and incident >= start:
        days = (incident - start).days
        if category == "health" and claim_type != "accident" and days < INITIAL_WAITING_DAYS:
            out.append(_reason("INITIAL_WAITING_PERIOD", cref, days=days, limit=INITIAL_WAITING_DAYS))
        if category == "life" and claim_type == "death" and days < LIFE_SUICIDE_WINDOW_DAYS:
            out.append(_reason("EARLY_DEATH_CLAIM", cref))
    before = [d["id"] for d in documents if any(f.get("code") == "DATE_BEFORE_POLICY" for f in d.get("findings") or [])]
    if before:
        out.append(
            _reason(
                "TREATMENT_BEFORE_COVER",
                [{"type": "document", "ref": i, "detail": "DATE_BEFORE_POLICY"} for i in before],
            )
        )
    return out


def _exclusion_reasons(claim: dict, plan: dict | None) -> list[dict]:
    text = " ".join(str(claim.get("description") or "").lower().split())
    if not text:
        return []
    excluded = " | ".join(
        list((plan or {}).get("exclusions") or []) + list(STANDARD_EXCLUSIONS.get(claim.get("category"), ()))
    )
    excluded = excluded.lower()
    out = []
    for concept, (said, excludes) in EXCLUSION_CONCEPTS.items():
        if _has(text, said) and _has(excluded, excludes):
            ev = [
                {"type": "claim", "ref": claim.get("claim_number"), "detail": f"description mentions {concept}"},
                {"type": "plan", "ref": (plan or {}).get("id"), "detail": "plan exclusions"},
            ]
            out.append(_reason("POSSIBLE_EXCLUSION", ev, concept=concept))
    return out


def _evidence_reasons(
    claim: dict, documents: list[dict], created: date | None, incident: date | None
) -> tuple[list, list, list]:
    """Missing evidence and inconsistencies. Returns (reasons, missing_evidence, inconsistencies)."""
    reasons, missing, inconsistent = [], [], []
    if not documents:
        reasons.append(
            _reason("NO_DOCUMENTS", [{"type": "claim", "ref": claim.get("claim_number"), "detail": "0 documents"}])
        )
        missing.append("supporting documents")
    else:
        present = {d.get("doc_type") for d in documents if d.get("review_decision") != "REJECTED"}
        for label, accepted in REQUIRED_DOCS.get((claim.get("category"), claim.get("claim_type")), {}).items():
            if not present.intersection(accepted):
                reasons.append(
                    _reason(
                        "MISSING_REQUIRED_DOCUMENT",
                        [{"type": "claim", "ref": claim.get("claim_number"), "detail": f"no {label}"}],
                        label=label,
                    )
                )
                missing.append(label)
    seen: set[tuple] = set()
    for d in documents:
        ref = [{"type": "document", "ref": d["id"], "detail": d.get("doc_type")}]
        if d.get("review_decision") == "REJECTED":
            reasons.append(_reason("DOCUMENT_REJECTED", ref, doc=d["id"]))
        for f in d.get("findings") or []:
            code = f.get("code")
            if code in UNREADABLE_FINDINGS and ("unread", d["id"]) not in seen:
                seen.add(("unread", d["id"]))
                reasons.append(_reason("DOCUMENT_UNREADABLE", [{**ref[0], "detail": code}], finding=code, doc=d["id"]))
            elif code in INCONSISTENT_FINDINGS and (code, d["id"]) not in seen:
                seen.add((code, d["id"]))
                message = INCONSISTENT_FINDINGS[code]
                reasons.append(
                    _reason("DOCUMENT_INCONSISTENT", [{**ref[0], "detail": code}], message=message, doc=d["id"])
                )
                inconsistent.append(f"document #{d['id']}: {message}")
    limit = LATE_AFTER_DAYS.get(claim.get("category"))
    if limit and created and incident and (created - incident).days > limit:
        cref = [{"type": "claim", "ref": claim.get("claim_number"), "detail": "incident and claim dates"}]
        reasons.append(_reason("LATE_SUBMISSION", cref, days=(created - incident).days, limit=limit))
    return reasons, missing, inconsistent


def _amounts(claim: dict, policy: dict | None, plan: dict | None, summary: dict) -> tuple[list[dict], dict]:
    """Amount reasons and the payable range (if admissible) with every arithmetic step."""
    claimed = float(claim.get("amount_claimed") or 0)
    steps = [{"step": "Amount claimed", "low": claimed, "high": claimed}]
    low = high = claimed
    reasons = []
    si = (policy or {}).get("sum_insured")
    if si is not None and claimed > si:
        low = high = float(si)
        reasons.append(
            _reason(
                "AMOUNT_ABOVE_SUM_INSURED",
                [{"type": "policy", "ref": policy.get("policy_number"), "detail": "sum insured"}],
            )
        )
        steps.append({"step": "Capped at the sum insured", "low": low, "high": high})
    billed = summary.get("billed_total")
    bills = summary.get("bill_documents", 0)
    if billed is not None:
        if billed + 0.01 < high:
            low = high = float(billed)
            reasons.append(
                _reason(
                    "CLAIM_EXCEEDS_BILLED",
                    [{"type": "claim_summary", "ref": claim.get("claim_number"), "detail": "billed total"}],
                )
            )
            steps.append({"step": "Capped at the billed documents total", "low": low, "high": high})
    elif bills:
        low = 0.0
        reasons.append(
            _reason(
                "BILL_AMOUNT_UNREAD",
                [{"type": "claim_summary", "ref": claim.get("claim_number"), "detail": "no bill amount read"}],
            )
        )
        steps.append({"step": "No bill amount read: lower end unconfirmed", "low": low, "high": high})
    features = (plan or {}).get("features") or {}
    rate, conditional = _percent(features.get("co_pay"))
    pref = [{"type": "plan", "ref": (plan or {}).get("id"), "detail": "co-payment"}]
    if rate and conditional:
        reasons.append(_reason("CONDITIONAL_CO_PAYMENT", pref, copay=features.get("co_pay")))
        low = round(low * (1 - rate), 2)
        steps.append({"step": f"If the {features.get('co_pay')} co-payment applies", "low": low, "high": high})
    elif rate:
        reasons.append(_reason("CO_PAYMENT", pref, copay=features.get("co_pay")))
        low, high = round(low * (1 - rate), 2), round(high * (1 - rate), 2)
        steps.append({"step": f"Less the {features.get('co_pay')} co-payment", "low": low, "high": high})
    if claim.get("category") == "motor" and claim.get("claim_type") in ("accident", "theft"):
        reasons.append(
            _reason("MOTOR_DEDUCTIBLE", [{"type": "plan", "ref": (plan or {}).get("id"), "detail": "deductible"}])
        )
        low, high = max(0.0, low - MOTOR_DEDUCTIBLE), max(0.0, high - MOTOR_DEDUCTIBLE)
        steps.append({"step": "Less the Rs. 1,000 deductible", "low": low, "high": high})
    return reasons, {"low": low, "high": high, "currency": "INR", "steps": steps, "if_admissible": True}


def assess(
    claim: dict, documents: list[dict], summary: dict, policy: dict | None, plan: dict | None, today: date | None = None
) -> dict:
    """Pure function. `claim`: claim facts (incl. the masked description text); `documents`: stored check results
    (review-bundle shape); `summary`: verification.claim_summary plus bill_documents; `policy`: policy record or None;
    `plan`: catalog plan (exclusions, features) or None."""
    incident, created = _date(claim.get("incident_date")), _date(claim.get("created_at")) or today
    reasons = _policy_reasons(claim, policy, incident) + _eligibility_reasons(claim, policy, documents, incident)
    reasons += _exclusion_reasons(claim, plan)
    evidence_reasons, missing, inconsistent = _evidence_reasons(claim, documents, created, incident)
    amount_reasons, payable = _amounts(claim, policy, plan, summary)
    reasons += evidence_reasons + amount_reasons
    if claim.get("status") in ("APPROVED", "REJECTED"):
        reasons.append(
            _reason(
                "ALREADY_DECIDED",
                [{"type": "claim", "ref": claim.get("claim_number"), "detail": "status"}],
                status=claim.get("status"),
            )
        )
    topics = ["cover", "exclusions", "claims"]
    if claim.get("category") == "health":
        topics.insert(2, "waiting_periods")
    if any(r["wording_topic"] == "limits" for r in reasons):
        topics.append("limits")
    base = {
        "claim_id": claim.get("id"),
        "claim_number": claim.get("claim_number"),
        "claim_status": claim.get("status"),
        "category": claim.get("category"),
        "claim_type": claim.get("claim_type"),
        "amount_claimed": claim.get("amount_claimed"),
        "policy": {
            k: (policy or {}).get(k)
            for k in ("policy_number", "status", "start_date", "end_date", "sum_insured", "plan_id")
        }
        if policy
        else None,
        "plan_terms_available": plan is not None,
        "reasons": reasons,
        "missing_evidence": missing,
        "inconsistencies": inconsistent,
        "payable_range": payable,
        "wording_topics": [
            {"topic": t, "query": WORDING_TOPICS[t][0], "sections": list(WORDING_TOPICS[t][1])} for t in topics
        ],
        "categories": sorted({r["category"] for r in reasons}),
        "rules_version": RULES_VERSION,
        "advisory": True,
        "disclaimer": DISCLAIMER,
    }
    if any(d.get("verification_status") == "PENDING" for d in documents):
        return {**base, "status": "DOCUMENTS_PENDING", "suggestion": None, "recommended_actions": [PENDING_ACTION]}
    if any(r["effect"] == "not_payable" for r in reasons):
        suggestion = "LIKELY_NOT_PAYABLE"
    elif any(r["effect"] == "information" for r in reasons):
        suggestion = "NEEDS_INFORMATION"
    else:
        suggestion = "LIKELY_PAYABLE"
    actions = [SUGGESTION_ACTIONS[suggestion]] + [r["next_step"] for r in reasons if r["effect"] != "info"]
    actions.append(ADVISORY_ACTION)
    return {**base, "status": "ASSESSED", "suggestion": suggestion, "recommended_actions": list(dict.fromkeys(actions))}
