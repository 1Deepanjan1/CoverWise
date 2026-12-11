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
INTENTS = STATUS_INTENTS + (
    "policy_question", "human", "action_request", "claim_decision", "greeting", "support_history"
)  # fmt: skip
ESCALATION_NUMBER = re.compile(r"\bESC-\d{5}\b", re.I)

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
        r"|\bpolic(y|ies) (status|details?|expiry)\b"
        r"|\bpolic(y|ies)\b[\w\s,&]{0,40}\bstatus\b",  # "claim, policy, payment and kyc status"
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
        r"|\bmy claim\b.{0,25}\b(going to|will|gonna) (be |get )?(approved|accepted|rejected|paid|settled)\b"
        r"|\bclaim\b.{0,40}\b(approved|accepted|paid|settled),? right\b"
        r"|\bshould i (buy|invest|choose|pick|cancel|surrender|switch|port|take)\b"
        r"|\b(legal|tax|financial|investment) advice\b"
    ),
    "greeting": re.compile(r"^(hi|hello|hey|thanks|thank you|ok|okay|good (morning|afternoon|evening))\b[\s!.]*$"),
    # P7 episodic memory: the customer's own earlier chats and support requests
    "support_history": re.compile(
        r"\besc-\d{5}\b"
        r"|\b(what happened|any (update|news)|updates?|status|progress|news)\b.{0,30}\b(request|complaint|escalation|"
        r"ticket|support case)s?\b"
        r"|\b(did|has|have) (anyone|someone|somebody|the team|your team|support|customer support)\b.{0,25}"
        r"\b(get|got|gotten|come) back\b"
        r"|\b(did|has|have) (anyone|someone|somebody|the team|your team|support|customer support)\b.{0,25}"
        r"\b(contact|call|reply|replied|respond|responded|email)\w*"
        r"|\bwhat (did|have) i (ask|asked|say|said|talk\w* about)\b"
        r"|\b(my|our) (previous|past|last|earlier|old) (chats?|conversations?|questions?)\b"
        r"|\b(chat|conversation|support) history\b"
        r"|\b(last time|previously|before|earlier)\b.{0,30}\b(i |we )?(asked|chatted|talked|spoke)\b"
        r"|\b(asked|chatted|talked|spoke)\b.{0,30}\b(last time|previously|before|earlier)\b"
    ),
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
# a question about the customer's OWN cover: it must be answered from their plan's documents, never another plan's
_PERSONAL = re.compile(
    r"\bmy (polic(y|ies)|plans?|cover(age)?|insurance|insurer|"
    r"(health|life|term|motor|car|bike|vehicle|travel|trip) (polic(y|ies)|plans?|insurance|cover))\b"
    r"|\bam i (covered|insured|eligible)\b|\bi(?:'m| am) (covered|insured)\b|\bcan i (claim|get)\b"
    r"|\bwill i (get|be (covered|paid|reimbursed))\b|\b(do|does) (i|my)\b.{0,20}\b(cover|get|have)\b"
)
_CATEGORY_WORDS = {
    **dict.fromkeys(("health", "medical"), "health"),
    **dict.fromkeys(("life", "term"), "life"),
    **dict.fromkeys(("motor", "car", "bike", "vehicle"), "motor"),
    **dict.fromkeys(("travel", "trip"), "travel"),
}
_ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "last": -1}
_CLARIFY_WORDS = {"claim": "claim_status", "polic": "policy_status", "payment": "payment_status", "kyc": "kyc_status"}


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def clauses(message: str) -> list[str]:
    return [c.strip(" ,") for c in _CLAUSE_SPLIT.split(message or "") if c and c.strip(" ,")]


_NEGATED_HUMAN = re.compile(
    r"\b(don'?t|do not|no need to|not)\b.{0,15}\b(want|need|like)?\b.{0,10}\b(talk|speak|chat)\b"
)


def clause_intents(clause: str) -> list[str]:
    norm = _norm(clause)
    if not re.search(r"[a-z0-9]{2}", norm):
        return []  # punctuation only ("?"): nothing to route; the customer is asked what it is about
    found = [name for name, pattern in PATTERNS.items() if pattern.search(norm)]
    if "human" in found and _NEGATED_HUMAN.search(norm):
        found.remove("human")  # "I don't want to talk to a person, just ..." is not a request for a person
    if "support_history" in found and "human" in found and not re.search(r"\b(talk|speak|chat) (to|with)\b", norm):
        found.remove("human")  # "Did customer support get back to me?" asks about a request, not for a new one
    if (
        "support_history" in found
        and any(i in STATUS_INTENTS for i in found)
        and not re.search(
            r"esc-\d{5}|request|complaint|escalation|ticket|history|get back|got back|contact|repl|respond", norm
        )
    ):
        found.remove("support_history")  # "the claim I asked about before" is a claim lookup (memory fills the number)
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
    if not status and not {"human", "action_request", "claim_decision", "greeting", "support_history"} & set(found):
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
    question = " ".join(policy_parts)[:500] or None
    personal = bool(policy_parts) and bool(_PERSONAL.search(_norm(" ".join(policy_parts))))
    hint_text = _norm(" ".join(policy_parts))
    if selection and selection.get("policy_number"):  # the customer picked a policy for last turn's question
        question, personal = pending.get("question"), True
        intents = [i for i in intents if i != "policy_status"]  # the number names the pick, not a status request
        hint_text = ""
        if "policy_question" not in intents:
            intents.append("policy_question")
    if selection and selection.get("policy_ref"):  # a remembered policy, picked from a topic question
        policy_numbers = sorted(set(policy_numbers) | {selection["policy_ref"]})
    hints = {cat for word, cat in _CATEGORY_WORDS.items() if re.search(rf"\b{word}\b", hint_text)}
    found = {
        "intents": intents,
        "clauses": len(parts),
        "policy_question": question,
        "personal_policy": personal,
        "category_hint": hints.pop() if len(hints) == 1 else None,
        "claim_numbers": claim_numbers,
        "policy_numbers": policy_numbers,
        "selection": selection,
        "singular_claim": singular_claim,
    }
    return apply_memory(found, message, conversation)


# ---------------------------------------------------------------- P7 memory: follow-ups and earlier conversations
# Memory holds identifiers only (claim and policy numbers, intents), never statuses: a remembered claim is always
# fetched again, so the customer sees where it stands now. Explicit words in the message win over memory, and a
# reference that could mean more than one thing is asked about instead of guessed.
_REFERS = re.compile(r"\b(it|its|it's|that|this|those|these|them|they|the same|same one|that one|this one)\b")
_FOLLOW_UP = re.compile(r"^(and|also|what about|how about|so|then|ok(ay)?,? (and|so|what)|and what about)\b")
_PAST = re.compile(
    r"\b(last time|before|previous(ly)?|earlier|the other day|last (chat|conversation|week|month)|i asked about)\b"
)
FOLLOW_UP_WORDS = 12
TOPIC_WORDS = {"claim_status": "claim", "policy_status": "policy", "payment_status": "payment", "kyc_status": "KYC"}


def _refs_for(memory: dict | None, intent: str) -> list[str]:
    return list(((memory or {}).get(intent)) or [])


def _use_refs(found: dict, intent: str, refs: list[str]) -> None:
    """Point this turn at remembered numbers. One number: use it. Several: ask which (never guess)."""
    if intent == "claim_status":
        if len(refs) == 1:
            found["claim_numbers"] = refs
        found["singular_claim"] = True  # no single remembered claim: ask which one if the customer has several
    elif intent in ("policy_status", "payment_status") and len(refs) == 1:
        found["policy_numbers"] = refs


def apply_memory(found: dict, message: str, conversation: dict) -> dict:
    """Use the conversation's topic (short-term) and the last conversation (episodic) for references the message
    leaves open. Returns `found` with a `memory` note saying what was used, for the audit trail and the tests."""
    if found.get("selection"):
        return found  # the customer answered our question: that answer is explicit
    norm = _norm(message)
    intents = list(found["intents"])
    status = [i for i in intents if i in STATUS_INTENTS]
    explicit = bool(found["claim_numbers"] or found["policy_numbers"])
    topic = [t for t in conversation.get("topic") or [] if isinstance(t, dict) and t.get("intent")]
    own_refs = conversation.get("refs") or {}
    previous = (conversation.get("previous") or {}).get("refs") or {}

    # "my claim from last time": an explicit topic with the number from earlier (this chat first, then the last one)
    if status and not explicit and _PAST.search(norm):
        used = []
        for intent in status:
            refs = _refs_for(own_refs, intent) or _refs_for(previous, intent)
            if refs:
                _use_refs(found, intent, refs)
                used.append(intent)
        if used:
            found["memory"] = {"used": "earlier", "intents": used}
        return found

    # a follow-up in the same chat: "and when was it submitted?", "what about that one?"
    unknown_only = set(intents) <= {"policy_question"}
    short = len(norm.split()) <= FOLLOW_UP_WORDS
    referring = bool(_REFERS.search(norm) or _FOLLOW_UP.search(norm))
    if explicit or not unknown_only or not short or not referring:
        return found
    if re.search(_COVERAGE, norm):  # "does it cover dental?": a document question; scope it to the policy discussed
        policies = {
            r for t in topic if t["intent"] in ("policy_status", "policy_question") for r in t.get("refs") or []
        }
        if len(policies) == 1:
            found["policy_numbers"] = sorted(policies)
            found["personal_policy"] = True
            found["memory"] = {"used": "topic", "intents": ["policy_question"]}
        return found
    statuses = sorted(
        (t for t in topic if t["intent"] in STATUS_INTENTS), key=lambda t: STATUS_INTENTS.index(t["intent"])
    )
    if len(statuses) == 1:
        t = statuses[0]
        found["intents"] = [t["intent"]]
        found["policy_question"], found["personal_policy"] = None, False
        _use_refs(found, t["intent"], list(t.get("refs") or []))
        found["memory"] = {"used": "topic", "intents": [t["intent"]]}
        return found
    nothing_to_refer_to = (
        not topic and int(conversation.get("turns") or 0) > 0 and not conversation.get("rag_conversation_id")
    )  # a document follow-up ("does it orbit fast?") goes to the assistant, which has that thread's history
    if len(statuses) > 1 or (nothing_to_refer_to and _REFERS.search(norm)):
        # it could mean several things (or we have nothing to refer to): ask, don't guess
        options = [TOPIC_WORDS[t["intent"]] for t in statuses] or list(TOPIC_WORDS.values())
        refs = {t["intent"]: list(t.get("refs") or []) for t in statuses}
        found["intents"] = []
        found["policy_question"], found["personal_policy"] = None, False
        found["ambiguous"] = {"kind": "pick_topic", "options": options, "refs": refs}
        found["memory"] = {"used": "ambiguous", "intents": sorted(refs)}
    return found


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
    if pending.get("kind") == "pick_policy":
        options = pending.get("options") or []
        match = POLICY_NUMBER.search(message or "")
        if match and match.group(0).upper() in options:
            return {"intent": "policy_question", "policy_number": match.group(0).upper()}
        for word, index in _ORDINALS.items():
            if re.search(rf"\b{re.escape(word)}\b", norm) and options and index < len(options):
                return {"intent": "policy_question", "policy_number": options[index]}
        if re.fullmatch(r"\d", norm) and 0 < int(norm) <= len(options):
            return {"intent": "policy_question", "policy_number": options[int(norm) - 1]}
        labels = pending.get("labels") or []
        named = [options[i] for i, label in enumerate(labels) if norm and len(norm) >= 3 and norm in label.lower()]
        return {"intent": "policy_question", "policy_number": named[0]} if len(named) == 1 else None
    if pending.get("kind") == "pick_topic":
        for word, intent in _CLARIFY_WORDS.items():
            if word in norm:
                refs = list((pending.get("refs") or {}).get(intent) or [])
                picked = {"intent": intent}
                if len(refs) == 1 and intent == "claim_status":
                    picked["claim_number"] = refs[0]
                elif len(refs) == 1 and intent in ("policy_status", "payment_status"):
                    picked["policy_ref"] = refs[0]
                return picked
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


def chosen_policy(state: dict) -> dict | None:
    policies = _evidence(state, "my_policies")
    if not isinstance(policies, list) or not policies:
        return None
    for number in _support(state).get("policy_numbers") or []:
        found = next((p for p in policies if (p.get("policy_number") or "").upper() == number), None)
        if found:
            return found
    return policies[0] if len(policies) == 1 else None


def policy_choice(state: dict) -> dict | None:
    """Which of the customer's policies a question about THEIR cover is about (None = not a personal question).

    state: wait (policies not loaded yet), unavailable (could not load them), none (no active policy),
    one (answer from that plan's documents) or many (ask which one)."""
    sup = _support(state)
    if not sup.get("personal_policy"):
        return None
    policies = _evidence(state, "my_policies")
    if not isinstance(policies, list):
        return {"state": "unavailable" if _tried(state, "my_policies") else "wait"}
    wanted = set(sup.get("policy_numbers") or [])
    if (sup.get("selection") or {}).get("policy_number"):
        wanted.add(sup["selection"]["policy_number"])
    named = [p for p in policies if (p.get("policy_number") or "").upper() in wanted]
    active = [p for p in policies if p.get("status") == "ACTIVE"]
    if named:
        candidates = named
    elif not active:
        return {"state": "none"}
    else:
        page_plan = ((state.get("conversation") or {}).get("scope") or {}).get("plan_id")
        on_page = [p for p in active if page_plan and p.get("plan_id") == page_plan]
        hint = sup.get("category_hint")
        by_category = [p for p in active if hint and p.get("category") == hint]
        candidates = on_page or by_category or active
    if len(candidates) == 1:
        return {"state": "one", "policy": candidates[0]}
    return {"state": "many", "options": candidates[:6]}


def _policy_answer_args(state: dict) -> dict | None:
    sup = _support(state)
    question = sup.get("policy_question")
    if not question or len(question) < 3:
        return None
    scope = (state.get("conversation") or {}).get("scope") or {}
    plan_id, category = scope.get("plan_id"), scope.get("category")
    choice = policy_choice(state)
    if choice and choice["state"] in ("wait", "many"):
        return None  # wait for the customer's policies, or ask which policy first
    if choice and choice["state"] == "one":
        mine = choice["policy"]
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
    if intents & {"policy_status", "policy_question"}:  # policy questions: to know which plans the customer holds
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
    if "support_history" in intents:
        out.append(("my_support_history", lambda s: {}, "Read the customer's own earlier chats and support requests"))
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
    choice = policy_choice(state) if "policy_question" in intents else None
    if choice and choice["state"] == "many":
        options = choice["options"]
        return {"next": "clarify", "reason": "several active policies could apply; ask which one",
                "clarification": {"kind": "pick_policy", "options": [p.get("policy_number") for p in options],
                                  "labels": [_policy_label(p) for p in options],
                                  "question": sup.get("policy_question")}}  # fmt: skip
    if sup.get("ambiguous"):
        return {"next": "clarify", "reason": "the reference could mean several things; ask which",
                "clarification": sup["ambiguous"]}  # fmt: skip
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
    asked = {"claim_status": "my_claims", "policy_status": "my_policies", "payment_status": "my_payments",
             "kyc_status": "my_kyc", "support_history": "my_support_history"}  # fmt: skip
    for intent, tool in asked.items():  # a lookup made only to scope a policy question is not an answer
        if intent in intents and _evidence(state, tool) is not None:
            return True
    return bool((policy_grounding(state) or {}).get("ok"))


def _policy_label(policy: dict) -> str:
    return f"{policy.get('policy_number')} · {policy.get('plan_name') or policy.get('category') or 'policy'}"


def policy_grounding(state: dict) -> dict | None:
    """Is the cited answer about the right plan? Never present another plan's wording as the customer's cover.

    Personal question with one policy: every citation must be that plan's document or a general (plan-less) one,
    otherwise the answer is dropped. General question: a note names the plans the sources describe when the
    customer does not hold them. Returns None when there is no usable answer."""
    answer = _evidence(state, "policy_answer")
    if not (isinstance(answer, dict) and not answer.get("refused") and answer.get("answer")):
        return None
    citations = answer.get("citations") or []
    if not citations:
        return {"ok": False}  # an answer without sources is not shown
    cited = {c.get("plan_id") for c in citations}
    choice = policy_choice(state)
    if choice and choice["state"] == "one":
        policy = choice["policy"]
        mine = policy.get("plan_id")
        if cited - {mine, None}:
            return {"ok": False, "reason": "other_plan"}
        prefix = f"For your policy {_policy_label(policy)}:"
        note = None
        if mine not in cited:
            note = GENERAL_ONLY_NOTE
        elif None in cited:
            note = GENERAL_PART_NOTE
        return {"ok": True, "prefix": prefix, "note": note}
    if choice and choice["state"] == "none":
        return {"ok": True, "prefix": NO_ACTIVE_POLICY_PREFIX, "note": None}
    if choice and choice["state"] == "unavailable":
        return {"ok": True, "prefix": POLICIES_UNAVAILABLE_PREFIX, "note": None}
    policies = _evidence(state, "my_policies")
    own = {p.get("plan_id") for p in policies if p.get("status") == "ACTIVE"} if isinstance(policies, list) else set()
    others = cited - own - {None}
    if not others:
        return {"ok": True, "prefix": None, "note": None}
    titles = list(dict.fromkeys(c.get("title") for c in citations if c.get("plan_id") in others and c.get("title")))
    holds = "a plan you hold" if isinstance(policies, list) else "necessarily your plan"
    return {"ok": True, "prefix": None,
            "note": f"These sources describe {', '.join(titles[:3])}, which is not {holds}; your own cover may "
                    "differ. Ask about \"my policy\" to check your plan's wording."}  # fmt: skip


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
NOT_IN_YOUR_PLAN = (
    "I couldn't find that in your plan's policy documents, so I won't guess or quote another plan's terms. Please "
    "check your policy wording, or choose 'Talk to a person'."
)
GENERAL_ONLY_NOTE = (
    "This comes from general CoverWise documents, not your plan's own wording; your policy wording always applies."
)
GENERAL_PART_NOTE = (
    "Part of this comes from general CoverWise documents rather than your plan's own wording; your policy wording "
    "always applies."
)
NO_ACTIVE_POLICY_PREFIX = (
    "You don't have an active policy with us, so this is general information from the CoverWise documents, not "
    "cover you hold:"
)
POLICIES_UNAVAILABLE_PREFIX = (
    "I couldn't load your policies just now, so this is general information and may not match your policy:"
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


def _or_list(words: list[str]) -> str:
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]


TOPIC_LABELS = {
    "claim_status": "claim status", "policy_status": "policy details", "payment_status": "payments",
    "kyc_status": "KYC", "policy_question": "policy questions", "human": "talking to a person",
    "support_history": "earlier chats", "action_request": "changes to your account",
    "claim_decision": "claim decisions",
}  # fmt: skip


def _history_lines(state: dict, lines: list, cards: list, steps_: list) -> None:
    """Earlier chats and support requests (P7). Only topics, numbers, dates and request states: a remembered claim's
    status is never repeated from memory; the customer is offered a fresh lookup instead."""
    history = _evidence(state, "my_support_history")
    if not isinstance(history, dict):
        return
    current = (state.get("conversation") or {}).get("id")
    earlier = [c for c in history.get("conversations") or [] if c.get("id") != current]
    requests = history.get("escalations") or []
    days = history.get("retention_days")
    if not earlier and not requests:
        lines.append(f"I don't have any earlier chats or support requests from you in the last {days} days.")
        return
    for e in requests[:3]:
        topics = ", ".join(TOPIC_LABELS.get(t, t) for t in e.get("topics") or []) or "your question"
        if e.get("status") == "OPEN":
            lines.append(f"Your support request {e['reference']} about {topics} from {_day(e.get('created_at'))} is "
                         "open. A member of our team will contact you; you don't need to ask again.")  # fmt: skip
        else:
            lines.append(f"Your support request {e['reference']} about {topics} was resolved on "
                         f"{_day(e.get('resolved_at'))}.")  # fmt: skip
        cards.append({"type": "escalation", "label": e["reference"], "status": e.get("status"),
                      "detail": f"{topics} · {_day(e.get('created_at'))}", "href": None})  # fmt: skip
    if earlier:
        last = earlier[0]
        topics = [TOPIC_LABELS.get(t, t) for t in last.get("topics") or [] if t != "support_history"]
        numbers = sorted({n for refs in (last.get("refs") or {}).values() for n in refs or []})
        text = f"In your last chat, on {_day(last.get('last_active_at'))}, you asked about "
        text += (", ".join(topics) or "general questions") + (f" ({', '.join(numbers[:4])})." if numbers else ".")
        lines.append(text)
        if (last.get("refs") or {}).get("claim_status"):
            steps_.append('Ask "What is the latest on my claim from last time?" to see where it stands now.')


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
    pending = (sup.get("resolution") or {}).get("clarification") or {}
    if decision == "clarify":
        options = pending.get("options") or []
        if pending.get("kind") == "pick_claim":
            question = "You have more than one claim. Which one do you mean?"
        elif pending.get("kind") == "pick_policy":
            question = "You have more than one active policy. Which one is your question about?"
            options = pending.get("labels") or options
        elif pending.get("refs"):
            question = f"Do you mean your {_or_list(options)}?"
        else:
            question = "Is your question about a claim, a policy, a payment or your KYC?"
        clarification = {"question": question, "options": options}
        lines.append(question)
    if not (decision == "clarify" and pending.get("kind") == "pick_claim"):
        _claim_lines(state, lines, cards, next_steps)
    _policy_lines(state, lines, cards, next_steps)
    _payment_lines(state, lines, cards, next_steps)
    _kyc_lines(state, lines, cards, next_steps)
    _history_lines(state, lines, cards, next_steps)

    answer = _evidence(state, "policy_answer")
    if "policy_question" in intents:
        failed = next((r for r in state.get("tool_results") or [] if r.get("tool") == "policy_answer"
                       and not r.get("ok")), None)  # fmt: skip
        grounding = policy_grounding(state)
        if grounding and grounding["ok"]:
            lines += [grounding.get("prefix"), answer["answer"], grounding.get("note")]
            citations = answer.get("citations") or []
        elif grounding and grounding.get("reason") == "other_plan":
            lines.append(NOT_IN_YOUR_PLAN)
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
