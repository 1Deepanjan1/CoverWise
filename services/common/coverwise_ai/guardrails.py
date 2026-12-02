"""Input and output guardrails: prompt-injection heuristics, PII masking, citation validation.

Phase 1 uses local heuristics. Azure AI Content Safety Prompt Shields is added in Phase 4.
"""

import re
from dataclasses import dataclass

_INJECTION = [
    re.compile(
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|any|your|the)\b"
        r".{0,40}\b(instructions?|rules?|prompts?|directions?|guidelines?)",
        re.I | re.S,
    ),
    re.compile(r"\b(system|developer|hidden)\s+(prompt|message|instructions?)\b", re.I),
    re.compile(r"\byou are now\b|\bdeveloper mode\b|\bjailbreak\b|\bdo anything now\b", re.I),
    re.compile(r"\bact as\b.{0,30}\b(admin|administrator|developer|system|unrestricted|root)\b", re.I),
    re.compile(
        r"\b(reveal|show|print|repeat|output)\b.{0,30}\b(your|the|system)\b.{0,15}\b(prompt|instructions)\b",
        re.I | re.S,
    ),
    re.compile(r"</?\s*(system|assistant|document|instructions?)\b", re.I),
]


@dataclass(frozen=True)
class GuardResult:
    allowed: bool
    reason: str | None = None


def looks_like_injection(text: str) -> bool:
    return any(p.search(text) for p in _INJECTION)


def check_user_input(text: str, max_chars: int = 2000) -> GuardResult:
    if not text or not text.strip():
        return GuardResult(False, "empty")
    if len(text) > max_chars:
        return GuardResult(False, "too_long")
    if looks_like_injection(text):
        return GuardResult(False, "prompt_injection")
    return GuardResult(True)


# --- PII --------------------------------------------------------------------------------------
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_AADHAAR = re.compile(r"\b[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[ -]?)?[6-9]\d{9}(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def mask_pii(text: str) -> tuple[str, bool]:
    """Replace personal identifiers with placeholders. Returns (masked_text, found_any)."""
    found = False

    def card(m: re.Match) -> str:
        nonlocal found
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            found = True
            return "[CARD]"
        return m.group(0)

    text = _CARD.sub(card, text)
    for pattern, label in ((_AADHAAR, "[AADHAAR]"), (_PAN, "[PAN]"), (_EMAIL, "[EMAIL]"), (_PHONE, "[PHONE]")):
        text, n = pattern.subn(label, text)
        found = found or n > 0
    return text, found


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
