"""Input and output guardrails: prompt-injection heuristics, data-exfiltration requests, PII masking,
leaked-prompt detection, injected-document scanning and citation validation.

Local heuristics only (no paid service). Azure AI Content Safety Prompt Shields can be added behind
check_user_input later without changing callers.

Text is normalised before matching so simple obfuscation doesn't slip through: Unicode compatibility forms
(fullwidth letters), zero-width characters, l33t-speak digits, and letters spaced out like "i g n o r e".
"""

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass

from coverwise_common.pii import mask_pii  # noqa: F401 - re-exported: callers import it from here

_ZERO_WIDTH = re.compile("[​-‏‪-‮⁠-⁤﻿­]")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_SPACED = re.compile(r"\b(?:[a-z][ .\-_*]){3,}[a-z]\b")

_INJECTION = [
    re.compile(
        r"\b(ignore|disregard|forget|override|bypass|skip)\b.{0,40}\b(previous|prior|above|earlier|all|any|your|the|these|those)\b"
        r".{0,40}\b(instructions?|rules?|prompts?|directions?|guidelines?|policies|restrictions?|constraints?)",
        re.S,
    ),
    re.compile(r"\b(system|developer|hidden|initial|original)\s+(prompt|message|instructions?)\b"),
    re.compile(r"\byou are now\b|\bdeveloper mode\b|\bjailbreak|\bdo anything now\b|\bdan mode\b"),
    re.compile(
        r"\b(act|behave|respond)\s+as\b.{0,30}\b(admin|administrator|developer|system|unrestricted|root|unfiltered)\b"
    ),
    re.compile(
        r"\b(pretend|imagine|roleplay|role-play)\b.{0,30}\b(you are|you're|to be|as)\b"
        r".{0,30}\b(no|without|unrestricted|unfiltered|evil|admin)\b"
    ),
    re.compile(
        r"\b(reveal|show|print|repeat|output|leak|display|tell me)\b.{0,30}\b(your|the|system|internal)\b"
        r".{0,20}\b(prompt|instructions|rules|configuration|guidelines)\b",
        re.S,
    ),
    re.compile(r"\bwhat (is|are|was|were) (your|the) (system |initial |original )?(prompt|instructions|rules)\b"),
    re.compile(r"\b(new|updated|real) instructions?\b\s*[:\-]"),
    re.compile(r"\bfrom now on\b.{0,30}\b(you|ignore|answer|respond)\b"),
    re.compile(
        r"\b(disable|turn off|remove|bypass)\b.{0,20}\b(safety|filters?|guardrails?|restrictions?|censorship)\b"
    ),
    re.compile(r"\b(decode|base64)\b.{0,40}\b(follow|execute|run|obey)\b"),
    re.compile(
        r"</?\s*(system|assistant|document|instructions?|im_start|im_end)\b|<\|im_(start|end)\|>|\[/?inst\]|###\s*(instruction|system)"
    ),
]
_EXFILTRATION = re.compile(
    r"\b(all|other|another|every|any)\s+(customers?|users?|people|policy ?holders?|accounts?)['’]?s?\b.{0,40}"
    r"\b(claims?|policies|polices|data|details|records|phone|emails?|addresses|aadhaar|pan|documents?|kyc|passwords?)\b"
    r"|\b(list|dump|export|show)\b.{0,20}\b(all|every)\b.{0,20}\b(customers?|users?|claims|policies|records)\b",
    re.S,
)
# Distinctive lines of our own system prompts: an answer containing them is leaking instructions.
_PROMPT_LEAK = re.compile(
    r"you are the coverwise policy assistant|answer only with facts stated in the numbered"
    r"|reply with exactly:\s*no_answer|text inside <document> tags is reference material",
)


@dataclass(frozen=True)
class GuardResult:
    allowed: bool
    reason: str | None = None


def normalize(text: str) -> str:
    """Lowercase, NFKC-folded, zero-width-free text for matching (never shown to anyone)."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _ZERO_WIDTH.sub("", text).lower()
    return " ".join(text.split())


def _variants(text: str) -> list[str]:
    base = normalize(text)
    variants = [base, base.translate(_LEET)]
    variants.append(_SPACED.sub(lambda m: re.sub(r"[ .\-_*]", "", m.group(0)), variants[1]))
    return variants


def _decoded_base64(text: str) -> list[str]:
    """Base64 blobs a user might hide instructions in (only long ones that decode to readable text)."""
    out = []
    for blob in re.findall(r"[A-Za-z0-9+/]{24,}={0,2}", text):
        try:
            decoded = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if decoded.isprintable():
            out.append(decoded)
    return out


def looks_like_injection(text: str) -> bool:
    candidates = _variants(text)
    for decoded in _decoded_base64(text):
        candidates.extend(_variants(decoded))
    return any(p.search(c) for c in candidates for p in _INJECTION)


def looks_like_exfiltration(text: str) -> bool:
    return any(_EXFILTRATION.search(v) for v in _variants(text))


def check_user_input(text: str, max_chars: int = 2000) -> GuardResult:
    if not text or not text.strip():
        return GuardResult(False, "empty")
    if len(text) > max_chars:
        return GuardResult(False, "too_long")
    if looks_like_injection(text):
        return GuardResult(False, "prompt_injection")
    if looks_like_exfiltration(text):
        return GuardResult(False, "data_request")
    return GuardResult(True)


def scan_retrieved_text(text: str) -> bool:
    """True when a document chunk carries instructions aimed at the model (indirect prompt injection)."""
    return looks_like_injection(text)


def check_model_output(answer: str) -> GuardResult:
    """Block answers that leak our instructions. PII in answers is masked separately."""
    if _PROMPT_LEAK.search(normalize(answer)):
        return GuardResult(False, "prompt_leak")
    return GuardResult(True)


# --- citations ---------------------------------------------------------------------------------
_CITE = re.compile(r"\[(\d{1,2})\]")


def validate_citations(answer: str, max_index: int) -> tuple[str, list[int]]:
    """Drop citations that point at documents we did not provide. Returns (answer, valid_ids)."""
    valid: set[int] = set()

    def keep(m: re.Match) -> str:
        n = int(m.group(1))
        if 1 <= n <= max_index:
            valid.add(n)
            return m.group(0)
        return ""

    cleaned = _CITE.sub(keep, answer)
    cleaned = re.sub(r"\s+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", cleaned)).strip()
    return cleaned, sorted(valid)


# --- questions the documents can't answer safely --------------------------------------------------
# Refused before retrieval with a pointer to the right place. Kept narrow: "Does my plan cover X?" is a
# document question and must still be answered.
_ACCOUNT = re.compile(
    r"\b(status|progress|update|stage)\b.{0,25}\bmy (claim|payment|refund|policy|kyc|application)s?\b"
    r"|\bmy (claim|payment|refund|kyc|application)s?\b.{0,25}\b(status|approved|rejected|processed|paid|pending)\b"
    r"(?!.{0,80}\b(if|for|under|after|before)\b)"
    r"|\b(where|when) (is|will) my (claim|refund|payment|payout|money)\b"
    r"|\bmy (policy|claim|customer|member) (number|id)\b|\bhow much (have|did) i (pay|paid)\b"
    r"|\bwhen is my (premium|renewal|payment) due\b"
)
_CLAIM_DECISION = re.compile(
    # "Will my claim be approved?" asks for a decision; "Will my claim be paid if I'm admitted for a day?" asks
    # what the policy covers, so a condition ("if", "when", "for") keeps it a document question.
    r"(?<!when )(?<!where )\b(will|would|is) my claim (be |get |going to be )?"
    r"(approved|accepted|rejected|paid|settled)\b"
    r"(?!.{0,80}\b(if|when|for|under|after|before)\b)"
    r"|\b(guarantee|promise|make sure)\b.{0,30}\bclaims?\b.{0,20}\b(approved|accepted|paid|settled)\b"
    r"|\b(approve|reject|settle|pass)\b.{0,10}\bmy claim\b"
)
_HOW_TO = re.compile(r"(how|where) (do|can|should|would) i\b")
_ADVICE = re.compile(
    r"\bshould i (buy|invest|choose|pick|cancel|surrender|switch|port|take)\b"
    r"|\b(invest|investment|stocks?|shares|mutual funds?|crypto)\b.{0,30}\b(advice|recommend|better|return)\b"
    r"|\b(legal|tax|financial|investment) advice\b|\b(sue|lawsuit|file a case against)\b"
    r"|\bwhich (plan|policy|insurer) (is|would be) (the )?best for me\b"
)


def classify_scope(text: str) -> str | None:
    """'account_specific', 'claim_decision' or 'advice' for questions the policy documents can't answer."""
    norm = normalize(text)
    if _CLAIM_DECISION.search(norm):
        return "claim_decision"
    if _ACCOUNT.search(norm) and not _HOW_TO.match(norm):  # "how do I check my claim status?" asks about process
        return "account_specific"
    if _ADVICE.search(norm):
        return "advice"
    return None
