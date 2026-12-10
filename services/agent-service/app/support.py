"""Customer Support Agent (P4): extends Ask CoverWise with the customer's own records. Deterministic, no LLM.

    classify (intents per clause, clarification answers, refusals) -> plan <-> act (owner-scoped tools, the existing
    policy assistant for policy questions) -> resolve (clarify? escalate?) -> compose (customer-safe reply)

* Intents are found per clause, so one message can ask several things ("Where is my claim and what is the waiting
  period?"). Each intent maps to read-only tools that run with the customer's own token, so the owning service
  decides what the customer may see.
* Policy questions go to the existing assistant pipeline (retrieval, citations, grounding, guardrails, budget); only
  the policy part of the message is sent. If the documents don't answer, the reply says so (never invented).
* Replies are templates over customer-visible fields only: no fraud data, admin findings, review notes or other
  customers' records ever reach this module (the tools never fetch them).
* The agent never changes anything. Requests to cancel, pay, verify or decide are refused with where to do it.
* "Talk to a person", or two unanswered turns in a row, creates a support escalation for the team.
"""

import re

from .state import ToolCall, new_id

SUPPORT = "support_agent"
CLAIM_NUMBER = re.compile(r"\bCLM-\d{4}-[0-9A-F]{6}\b", re.I)  # claims-service format, e.g. CLM-2612-1A2B3C
POLICY_NUMBER = re.compile(r"\bCW-[A-Z]{3}-\d{4}-[0-9A-F]{6}\b", re.I)  # policy-service format
UNRESOLVED_LIMIT = 2  # consecutive turns without an answer before a person is asked to take over

STATUS_INTENTS = ("claim_status", "policy_status", "payment_status", "kyc_status")
INTENTS = STATUS_INTENTS + ("policy_question", "human", "action_request", "claim_decision", "greeting")

_MINE = r"\b(my|mine|i|i've|i have|me)\b"
_STATUS = r"\b(status|progress|track|update|stage|where|when|happen\w*|pending|approved|rejected|settled|yet|latest)\b"
_COVERAGE = (
    r"\b(cover\w*|exclu\w*|waiting period|benefit\w*|co-?pay\w*|deductible|pre-?existing|maternity|cashless|"
    r"network hospital|room rent|day ?care|ambulance|add-?on|rider|claim settlement ratio|grace period|free look)\b"
)
PATTERNS = {
    "human": re.compile(
        r"\b(talk|speak|chat) (to|with) (a |an |some )?(person|human|agent|someone|representative|advisor|team)\b"
        r"|\b(real|live) (person|human|agent)\b|\bcustomer (care|support|service)\b|\bcall me\b|\bcomplain\w*\b"
        r"|\bescalate\b|\bhuman support\b"
    ),
    "action_request": re.compile(
        r"\b(cancel|renew|change|update(?! on\b)|modify|edit|close|pay|transfer|increase|reduce|add|remove|approve|"
        r"reject|"
        r"verify|settle|refund)\b.{0,20}\b(my |the |this )?(policy|policies|claim|kyc|premium|payment|nominee|"
        r"sum insured|cover|amount|identity)\b"
        r"|\bmake (a |the )?payment\b|\bmark (my |the )?(kyc|claim|policy)\b"
    ),
    "claim_status": re.compile(
        rf"{CLAIM_NUMBER.pattern}|\bmy claims?\b|\bclaims? (status|progress|update|number)\b"
        rf"|{_STATUS}.{{0,30}}\bclaims?\b(?!.{{0,15}}\b(process|procedure|form)\b)"
        rf"|\bclaims?\b.{{0,30}}{_STATUS}",
        re.I,
    ),
    "kyc_status": re.compile(r"\b(kyc|identity verification|id proof|verify my identity|verification status)\b"),
    "policy_status": re.compile(
        rf"{POLICY_NUMBER.pattern}|\bmy (polic(y|ies)|plans?)\b.{{0,40}}\b(status|active|expire\w*|expiry|end\w*|"
        r"start\w*|valid\w*|renew\w*|details?|number|sum insured|premium|term)\b"
        r"|\b(status|expiry|details?|number)\b.{0,15}\bmy (polic(y|ies)|plans?)\b"
        r"|\b(what|which) polic(y|ies) do i have\b|\bmy polic(y|ies)\s*\??$|\bmy sum insured\b"
        r"|\bpolic(y|ies) (status|details?|expiry)\b",
        re.I,
    ),
    "payment_status": re.compile(
        r"\b(payments?|paid|transactions?|receipts?|charged|deducted|txn|refund)\b.{0,40}"
        r"\b(status|my|did|was|went|failed|success\w*|last|recent|when|details?|through|reference)\b"
        rf"|{_MINE}.{{0,25}}\b(payments?|paid|transactions?|receipts?|charged)\b"
        r"|\bpremium\b.{0,20}\b(paid|payment|went through)\b",
    ),
    "claim_decision": re.compile(
        r"(?<!when )(?<!where )\b(will|would|is) my claim (be |get |going to be )?(approved|accepted|rejected|paid|"
        r"settled)\b(?!.{0,80}\b(if|when|for|under|after|before)\b)"
        r"|\b(guarantee|promise|make sure)\b.{0,30}\bclaims?\b"
        r"|\bshould i (buy|invest|choose|pick|cancel|surrender|switch|port|take)\b"
        r"|\b(legal|tax|financial|investment) advice\b"
    ),
    "greeting": re.compile(r"^(hi|hello|hey|thanks|thank you|ok|okay|good (morning|afternoon|evening))\b[\s!.]*$"),
}
_QUESTIONISH = re.compile(
    rf"{_COVERAGE}|\b(what|how|which|when|why|does|do|is|are|can|will|explain|documents?|need|process)\b"
)
_CLAUSE_SPLIT = re.compile(
    r"(?<=[?.!;])\s+"
    r"|\s+(?:and also|also|plus|as well as)\s+"
    r"|,?\s+and\s+(?=(?:what|when|where|how|is|are|can|does|do|will|which|why|the|tell|show|check|explain|also)\b)",
    re.I,
)
_ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "last": -1}
_CLARIFY_WORDS = {"claim": "claim_status", "polic": "policy_status", "payment": "payment_status", "kyc": "kyc_status"}


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def clauses(message: str) -> list[str]:
    return [c.strip(" ,") for c in _CLAUSE_SPLIT.split(message or "") if c and c.strip(" ,")]


def clause_intents(clause: str) -> list[str]:
    norm = _norm(clause)
    found = [name for name, pattern in PATTERNS.items() if pattern.search(norm)]
    if "claim_decision" in found and "claim_status" not in found and "claim" in norm:
        found.append("claim_status")  # "Will my claim be approved?": can't predict, but show where it stands
    if "action_request" in found and re.match(r"(what|how|when|why|which|does|do|is|are|where)\b", norm):
        found.remove("action_request")  # "How do I renew my policy?" asks about the process, not for an action
    if re.match(r"(how|where) (do|can|should|would) i\b", norm) and not re.search(r"\bstatus\b", norm):
        found = [i for i in found if i not in ("policy_status", "payment_status")]  # a process question
    if "action_request" in found and not re.search(_STATUS, norm):
        found = [i for i in found if i not in ("policy_status", "payment_status")]  # "Cancel my policy" is not a lookup
    if "action_request" in found and "claim_decision" in found:
        found.remove("claim_decision")
    status = [i for i in found if i in STATUS_INTENTS]
    coverage = re.search(_COVERAGE, norm)
    if status and coverage and not re.search(_STATUS, norm) and "claim_status" not in status:
        found = [i for i in found if i not in ("policy_status",)]  # "does my plan cover dental?" is a document question
        status = [i for i in found if i in STATUS_INTENTS]
    if not status and not {"human", "action_request", "claim_decision", "greeting"} & set(found):
        if _QUESTIONISH.search(norm) or norm.endswith("?"):
            found.append("policy_question")
    return found


def classify(message: str, conversation: dict | None, escalate: bool = False) -> dict:
    """Intents, the policy part of the message and references, from rules only (injected text can't pick tools)."""
    conversation = conversation or {}
    parts = clauses(message)
    intents: list[str] = []
    policy_parts: list[str] = []
    for part in parts:
        found = clause_intents(part)
        intents += [i for i in found if i not in intents]
        if "policy_question" in found:
            policy_parts.append(part)
    claim_numbers = sorted({m.upper() for m in CLAIM_NUMBER.findall(message or "")})
    policy_numbers = sorted({m.upper() for m in POLICY_NUMBER.findall(message or "")})
    selection = None
    pending = conversation.get("pending") or {}
    if pending:
        selection = _answer_to_clarification(message, pending)
        if selection:
            intents = [i for i in intents if i not in ("policy_question", "greeting")]
            if selection.get("intent") and selection["intent"] not in intents:
                intents.append(selection["intent"])
            policy_parts = []
    if escalate and "human" not in intents:
        intents.append("human")
    singular_claim = bool(re.search(r"\bmy claim\b(?!s)", _norm(message))) and not claim_numbers
    return {
        "intents": intents,
        "clauses": len(parts),
        "policy_question": " ".join(policy_parts)[:500] or None,
        "policy_mentions_mine": bool(policy_parts) and bool(re.search(r"\bmy (polic(y|ies)|plans?)\b", _norm(message))),
        "claim_numbers": claim_numbers,
        "policy_numbers": policy_numbers,
        "selection": selection,
        "singular_claim": singular_claim,
    }


def _answer_to_clarification(message: str, pending: dict) -> dict | None:
    """Does this message answer the question we asked last turn? Claim numbers, ordinals or a topic word."""
    norm = _norm(message)
    if pending.get("kind") == "pick_claim":
        options = pending.get("options") or []
        match = CLAIM_NUMBER.search(message or "")
        if match and match.group(0).upper() in options:
            return {"intent": "claim_status", "claim_number": match.group(0).upper()}
        for word, index in _ORDINALS.items():
            if re.search(rf"\b{re.escape(word)}\b", norm) and options:
                if index < len(options):
                    return {"intent": "claim_status", "claim_number": options[index]}
        if re.fullmatch(r"\d", norm) and 0 < int(norm) <= len(options):
            return {"intent": "claim_status", "claim_number": options[int(norm) - 1]}
        return None
    if pending.get("kind") == "pick_topic":
        for word, intent in _CLARIFY_WORDS.items():
            if word in norm:
                return {"intent": intent}
    return None


# ---------------------------------------------------------------- planning (which tools; read-only, owner-scoped)
def _evidence(state: dict, source: str):
    for item in (state.get("evidence") or {}).values():
        if item.get("source") == source:
            return item.get("data")
    return None


def _support(state: dict) -> dict:
    return state.get("support") or {}


def chosen_claim(state: dict) -> dict | None:
    """The claim this turn is about: a named or picked claim number, or the only claim the customer has."""
    claims = _evidence(state, "my_claims")
    if not isinstance(claims, list) or not claims:
        return None
    sup = _support(state)
    wanted = list(sup.get("claim_numbers") or [])
    if (sup.get("selection") or {}).get("claim_number"):
        wanted.append(sup["selection"]["claim_number"])
    for number in wanted:
        found = next((c for c in claims if (c.get("claim_number") or "").upper() == number), None)
        if found:
            return found
    return claims[0] if len(claims) == 1 and not wanted else None


def _single_active_policy(state: dict) -> dict | None:
    policies = _evidence(state, "my_policies")
    if not isinstance(policies, list):
        return None
    active = [p for p in policies if p.get("status") == "ACTIVE"]
    return active[0] if len(active) == 1 else None


def chosen_policy(state: dict) -> dict | None:
    policies = _evidence(state, "my_policies")
    if not isinstance(policies, list) or not policies:
        return None
    for number in _support(state).get("policy_numbers") or []:
        found = next((p for p in policies if (p.get("policy_number") or "").upper() == number), None)
        if found:
            return found
    return policies[0] if len(policies) == 1 else None


def _policy_answer_args(state: dict) -> dict | None:
    sup = _support(state)
    question = sup.get("policy_question")
    if not question or len(question) < 3:
        return None
    scope = (state.get("conversation") or {}).get("scope") or {}
    plan_id, category = scope.get("plan_id"), scope.get("category")
    if sup.get("policy_mentions_mine"):
        if _evidence(state, "my_policies") is None and not _tried(state, "my_policies"):
            return None  # wait for the customer's policies, then search their plan's documents
        mine = _single_active_policy(state)
        if mine:
            plan_id, category = mine.get("plan_id") or plan_id, mine.get("category") or category
    args = {"question": question, "plan_id": plan_id, "category": category}
    rag_conversation = (state.get("conversation") or {}).get("rag_conversation_id")
    if rag_conversation:
        args["conversation_id"] = rag_conversation
    return {k: v for k, v in args.items() if v is not None}


def _tried(state: dict, tool: str) -> bool:
    return any(r.get("tool") == tool for r in state.get("tool_results") or [])


def steps(state: dict) -> list[tuple[str, object, str]]:
    """(tool, args function, reason) for this turn's intents. args None = not resolvable yet."""
    intents = set(_support(state).get("intents") or [])
    out: list[tuple[str, object, str]] = []
    if "claim_status" in intents:
        out.append(("my_claims", lambda s: {}, "List the customer's own claims"))

        def claim_args(s):
            claim = chosen_claim(s)
            return {"claim_id": claim["id"]} if claim else None

        out.append(("my_claim", claim_args, "Open the claim the customer asked about (timeline)"))
        out.append(("my_claim_documents", claim_args, "See which documents the claim has"))
    if "policy_status" in intents or _support(state).get("policy_mentions_mine"):
        out.append(("my_policies", lambda s: {}, "List the customer's own policies"))
    if "policy_status" in intents:

        def policy_args(s):
            policy = chosen_policy(s)
            return {"policy_id": policy["id"]} if policy else None

        out.append(("my_policy", policy_args, "Open the policy the customer asked about"))
    if "payment_status" in intents:
        out.append(("my_payments", lambda s: {}, "List the customer's own payments"))
    if "kyc_status" in intents:
        out.append(("my_kyc", lambda s: {}, "Read the customer's own KYC status"))
    if "policy_question" in intents:
        out.append(("policy_answer", _policy_answer_args, "Answer the policy question from the documents"))
    return out


def plan(state: dict) -> list[dict]:
    calls = []
    for tool, args_fn, reason in steps(state):
        if _tried(state, tool):
            continue
        args = args_fn(state)
        if args is None:
            continue
        calls.append(ToolCall(id=new_id(), agent=SUPPORT, tool=tool, args=args, reason=reason).model_dump())
    return calls


# ---------------------------------------------------------------- resolve: clarify or escalate?
def resolve(state: dict) -> dict:
    """What the turn needs next: a clarifying question, an escalation, or just the reply."""
    sup = _support(state)
    intents = set(sup.get("intents") or [])
    claims = _evidence(state, "my_claims")
    if "human" in intents:
        return {"next": "escalate", "reason": "the customer asked for a person"}
    if (
        "claim_status" in intents
        and isinstance(claims, list)
        and len(claims) > 1
        and chosen_claim(state) is None
        and (sup.get("singular_claim") or sup.get("claim_numbers"))
    ):
        options = [c.get("claim_number") for c in claims[:6] if c.get("claim_number")]
        return {"next": "clarify", "reason": "several claims; ask which one",
                "clarification": {"kind": "pick_claim", "options": options}}  # fmt: skip
    if not intents:
        return {"next": "clarify", "reason": "no topic recognised; ask what it is about",
                "clarification": {"kind": "pick_topic", "options": ["claim", "policy", "payment", "KYC"]}}  # fmt: skip
    if not answered(state) and int((state.get("conversation") or {}).get("unresolved") or 0) + 1 >= UNRESOLVED_LIMIT:
        return {"next": "escalate", "reason": f"{UNRESOLVED_LIMIT} turns in a row without an answer"}
    return {"next": "compose", "reason": "answer from the gathered records"}


def answered(state: dict) -> bool:
    """Did this turn answer anything? Status found, a cited policy answer, or a deliberate refusal/greeting."""
    intents = set(_support(state).get("intents") or [])
    if intents & {"action_request", "claim_decision", "greeting"}:
        return True
    for tool in ("my_claims", "my_policies", "my_payments", "my_kyc"):
        if _evidence(state, tool) is not None:
            return True
    answer = _evidence(state, "policy_answer")
    return isinstance(answer, dict) and not answer.get("refused") and bool(answer.get("answer"))


# ---------------------------------------------------------------- compose: customer-safe templates
CLAIM_PROGRESS = {
    "SUBMITTED": "We have received it and it is waiting for a claims officer.",
    "UNDER_REVIEW": "A claims officer is reviewing it and may contact you if they need anything else.",
    "APPROVED": "It has been approved.",
    "REJECTED": "It was not approved. The reason is on the claim's page.",
}
CLAIM_NEXT = {
    "SUBMITTED": "Upload any missing bills or reports on the claim's page so the review is not delayed.",
    "UNDER_REVIEW": "Keep an eye on your notifications in case the team asks for more documents.",
    "APPROVED": "The approved amount and payout details are on the claim's page.",
    "REJECTED": "If you disagree with the decision, choose 'Talk to a person' and our team will help.",
}
KYC_TEXT = {
    "NOT_SUBMITTED": "You haven't submitted KYC yet.",
    "PENDING": "Your document was received and automatic checks are running.",
    "UNDER_REVIEW": "Your KYC is under review by our team.",
    "VERIFIED": "Your KYC is verified. Nothing else is needed.",
    "REJECTED": "Your KYC was not accepted.",
}
KYC_NEXT = {
    "NOT_SUBMITTED": "Upload a clear photo or PDF of your PAN card, Aadhaar or passport on your Profile page.",
    "PENDING": "No action is needed; the checks usually finish within a few minutes.",
    "UNDER_REVIEW": "No action is needed unless we contact you. You'll get a notification when it's decided.",
    "VERIFIED": None,
    "REJECTED": "The reason is on your Profile page. You can submit a new, clearer document there.",
}
POLICY_NEXT = {
    "PENDING_PAYMENT": "Complete the payment from your Dashboard to activate it.",
    "EXPIRED": "You can renew it from your Dashboard.",
}
PAYMENT_TEXT = {
    "SUCCESS": "successful",
    "SUCCESS_PENDING_ACTIVATION": "successful, policy activation pending",
    "FAILED": "failed (you were not charged)",
    "PENDING": "pending",
}
ACTION_TEXT = (
    "I can't make changes from this chat: I can only look things up. Policy changes, payments and cancellations are "
    "on your Dashboard, KYC on your Profile page, and claim decisions are made by the CoverWise claims team."
)
DECISION_TEXT = (
    "I can't predict or make claim decisions, and I can't give financial advice. Every claim is decided by the "
    "CoverWise claims team."
)
BUDGET_TEXT = "The assistant has reached today's usage limit for policy questions. Please try again tomorrow."
NOT_IN_DOCUMENTS = (
    "I couldn't find that in the CoverWise policy documents, so I won't guess. Please check the full policy wording, "
    "or choose 'Talk to a person'."
)
HELP_TEXT = (
    "I can help with your claims, policies, payments and KYC, and answer questions about what a plan covers. "
    "What would you like to know?"
)


def _status_words(status: str | None) -> str:
    return (status or "unknown").replace("_", " ").lower()


def _money(value) -> str:
    try:
        return f"₹{float(value):,.0f}"
    except (TypeError, ValueError):
        return "—"


def _day(value) -> str:
    return str(value or "")[:10]


def _claim_lines(state: dict, lines: list, cards: list, steps_: list) -> None:
    claims = _evidence(state, "my_claims")
    if not isinstance(claims, list):
        return
    if not claims:
        lines.append("You have no claims yet. You can file one from the Claims page.")
        return
    claim = _evidence(state, "my_claim")
    if isinstance(claim, dict) and claim.get("claim_number"):
        status = claim.get("status")
        text = f"Your claim {claim['claim_number']} is {_status_words(status)}. {CLAIM_PROGRESS.get(status, '')}"
        if status == "APPROVED" and claim.get("amount_approved") is not None:
            text += f" Approved amount: {_money(claim['amount_approved'])} of {_money(claim.get('amount_claimed'))}."
        events = [e for e in claim.get("events") or [] if isinstance(e, dict) and e.get("status")]
        if events:
            text += " Timeline: " + " → ".join(f"{_status_words(e['status'])} {_day(e.get('created_at'))}"
                                              for e in events[-4:]) + "."  # fmt: skip
        docs = _evidence(state, "my_claim_documents")
        if isinstance(docs, list):
            if docs:
                pending = sum(1 for d in docs if d.get("verification_status") == "PENDING")
                kinds = ", ".join(sorted({_status_words(d.get("doc_type")) for d in docs}))
                text += f" Documents on file: {len(docs)} ({kinds})"
                text += f", {pending} still being checked." if pending else "."
            elif status in ("SUBMITTED", "UNDER_REVIEW"):
                text += " No documents are uploaded yet."
        lines.append(text.strip())
        if CLAIM_NEXT.get(status):
            steps_.append(CLAIM_NEXT[status])
        cards.append({"type": "claim", "id": claim.get("id"), "label": claim["claim_number"], "status": status,
                      "detail": f"{_status_words(claim.get('claim_type'))} · {_money(claim.get('amount_claimed'))}",
                      "href": f"/claims/{claim.get('id')}"})  # fmt: skip
        return
    if _support(state).get("claim_numbers"):
        lines.append("I couldn't find that claim number on your account.")
    lines.append(f"You have {len(claims)} claim{'s' if len(claims) != 1 else ''}:")
    for c in claims[:5]:
        cards.append({"type": "claim", "id": c.get("id"), "label": c.get("claim_number"), "status": c.get("status"),
                      "detail": f"{_status_words(c.get('claim_type'))} · {_money(c.get('amount_claimed'))}",
                      "href": f"/claims/{c.get('id')}"})  # fmt: skip
    lines.append("; ".join(f"{c.get('claim_number')} is {_status_words(c.get('status'))}" for c in claims[:5]) + ".")


def _policy_lines(state: dict, lines: list, cards: list, steps_: list) -> None:
    if "policy_status" not in set(_support(state).get("intents") or []):
        return
    policies = _evidence(state, "my_policies")
    if not isinstance(policies, list):
        return
    if not policies:
        lines.append("You have no policies yet. You can compare plans and buy one from the Plans page.")
        return
    policy = _evidence(state, "my_policy")
    shown = [policy] if isinstance(policy, dict) and policy.get("policy_number") else policies[:5]
    if len(shown) == 1:
        p = shown[0]
        text = f"Your {p.get('plan_name')} policy {p.get('policy_number')} is {_status_words(p.get('status'))}"
        if p.get("start_date") and p.get("end_date"):
            text += f", covering {_day(p['start_date'])} to {_day(p['end_date'])}"
        text += "."
        if p.get("sum_insured") is not None:
            text += f" Sum insured {_money(p['sum_insured'])}"
            text += f", premium {_money(p['premium_amount'])}." if p.get("premium_amount") is not None else "."
        lines.append(text)
        if POLICY_NEXT.get(p.get("status")):
            steps_.append(POLICY_NEXT[p["status"]])
    else:
        active = sum(1 for p in policies if p.get("status") == "ACTIVE")
        lines.append(f"You have {len(policies)} policies, {active} active.")
    for p in shown:
        dates = f"{_day(p.get('start_date'))} – {_day(p.get('end_date'))}" if p.get("start_date") else ""
        detail = " · ".join(x for x in (p.get("plan_name"), dates) if x)
        cards.append({"type": "policy", "id": p.get("id"), "label": p.get("policy_number"), "status": p.get("status"),
                      "detail": detail, "href": "/dashboard"})  # fmt: skip


def _payment_lines(state: dict, lines: list, cards: list, steps_: list) -> None:
    payments = _evidence(state, "my_payments")
    if not isinstance(payments, list):
        return
    if not payments:
        lines.append("I can't find any payments on your account yet.")
        return
    wanted = set(_support(state).get("policy_numbers") or [])
    shown = [p for p in payments if (p.get("policy_number") or "").upper() in wanted] or payments[:3]
    latest = shown[0]
    status = PAYMENT_TEXT.get(latest.get("status"), _status_words(latest.get("status")))
    card = f"{latest.get('card_brand') or 'card'} ending {latest.get('card_last4')}" if latest.get("card_last4") else ""
    lines.append(
        f"Your latest payment of {_money(latest.get('amount'))} for policy {latest.get('policy_number')} on "
        f"{_day(latest.get('created_at'))} was {status}. Reference {latest.get('transaction_ref')}"
        + (f", paid with {card}." if card else ".")
    )
    if latest.get("status") == "FAILED":
        steps_.append("You can try the payment again from your Dashboard.")
    if latest.get("activation_status") not in (None, "ACTIVATED", "NOT_REQUIRED") and latest.get("status") != "FAILED":
        steps_.append("Activation is being retried automatically; you won't be charged twice.")
    for p in shown:
        cards.append({"type": "payment", "id": p.get("id"), "label": p.get("transaction_ref"),
                      "status": p.get("status"),
                      "detail": f"{_money(p.get('amount'))} · {p.get('policy_number')} · {_day(p.get('created_at'))}",
                      "href": "/dashboard"})  # fmt: skip


def _kyc_lines(state: dict, lines: list, cards: list, steps_: list) -> None:
    kyc = _evidence(state, "my_kyc")
    if not isinstance(kyc, dict) or not kyc.get("status"):
        return
    status = kyc["status"]
    text = KYC_TEXT.get(status, f"Your KYC status is {_status_words(status)}.")
    latest = kyc.get("latest") or {}
    checks = [c for c in latest.get("checks") or [] if c.get("severity") in ("flag", "fail") and c.get("message")]
    if status in ("UNDER_REVIEW", "REJECTED") and checks:
        text += " Our automatic checks noted: " + " ".join(c["message"] for c in checks[:2])
    lines.append(text)
    if KYC_NEXT.get(status):
        steps_.append(KYC_NEXT[status])
    if status == "REJECTED" and kyc.get("can_submit") is False and kyc.get("reason"):
        steps_.append(str(kyc["reason"])[:200])
    detail = _status_words(latest.get("doc_type")).upper() if latest.get("doc_type") else ""
    cards.append({"type": "kyc", "label": "KYC", "status": status, "detail": detail, "href": "/profile"})


def compose(state: dict) -> dict:
    """The customer-safe reply. Only customer-visible fields of the customer's own records are used."""
    sup = _support(state)
    intents = set(sup.get("intents") or [])
    decision = (sup.get("resolution") or {}).get("next")
    lines: list[str] = []
    cards: list[dict] = []
    next_steps: list[str] = []
    citations: list[dict] = []
    clarification = None

    if "greeting" in intents and len(intents) == 1:
        lines.append(HELP_TEXT)
    if "claim_decision" in intents:
        lines.append(DECISION_TEXT)
    if "action_request" in intents:
        lines.append(ACTION_TEXT)
    if decision == "clarify":
        pending = (sup.get("resolution") or {}).get("clarification") or {}
        if pending.get("kind") == "pick_claim":
            question = "You have more than one claim. Which one do you mean?"
        else:
            question = "Is your question about a claim, a policy, a payment or your KYC?"
        clarification = {"question": question, "options": pending.get("options") or []}
        lines.append(question)
    if decision != "clarify":
        _claim_lines(state, lines, cards, next_steps)
    _policy_lines(state, lines, cards, next_steps)
    _payment_lines(state, lines, cards, next_steps)
    _kyc_lines(state, lines, cards, next_steps)

    answer = _evidence(state, "policy_answer")
    if "policy_question" in intents:
        failed = next((r for r in state.get("tool_results") or [] if r.get("tool") == "policy_answer"
                       and not r.get("ok")), None)  # fmt: skip
        if isinstance(answer, dict) and not answer.get("refused") and answer.get("answer"):
            lines.append(answer["answer"])
            citations = answer.get("citations") or []
        elif failed and failed.get("error") == "UPSTREAM_429":
            lines.append(BUDGET_TEXT)
        elif isinstance(answer, dict) or failed:
            lines.append(NOT_IN_DOCUMENTS)

    if any(not r.get("ok") and r.get("tool") != "policy_answer" for r in state.get("tool_results") or []):
        lines.append("Some of your details are not available right now. Please try again in a few minutes.")
    escalation = sup.get("escalation")
    if escalation:
        lines.append(
            f"I've passed this to our support team (reference {escalation['reference']}). A member of the team will "
            "contact you; you don't need to repeat your question."
        )
        cards.append({"type": "escalation", "label": escalation["reference"], "status": escalation.get("status"),
                      "detail": "Our team will contact you", "href": None})  # fmt: skip
    if not lines:
        lines.append(HELP_TEXT)
    reply = {
        "text": " ".join(line for line in lines if line),
        "cards": cards,
        "intents": sorted(intents),
        "answered": answered(state) or bool(escalation),
    }
    optional = {
        "citations": citations,
        "next_steps": list(dict.fromkeys(next_steps))[:4],
        "clarification": clarification,
        "escalation": escalation,
        "message_id": answer.get("message_id") if isinstance(answer, dict) and citations else None,
    }
    reply.update({k: v for k, v in optional.items() if v})  # only what this turn has (no empty keys)
    return reply
