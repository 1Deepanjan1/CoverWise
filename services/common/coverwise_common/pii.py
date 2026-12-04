"""Personal-data masking shared by AI guardrails, KYC and logging.

Masks identifiers with labelled placeholders. It errs on the side of masking: a policy amount that happens to
look like a phone number is masked too, which is acceptable for prompts, caches and logs.
"""

import re

_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_AADHAAR = re.compile(r"(?<!\d)(?<!\d )[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![ -]?\d)")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PASSPORT = re.compile(r"\b[A-PR-WY][1-9]\d{6}\b")
_DRIVING_LICENCE = re.compile(r"\b[A-Z]{2}[ -]?\d{2}[ -]?(?:19|20)\d{2}[ -]?\d{7}\b")
_VOTER_ID = re.compile(r"\b[A-Z]{3}\d{7}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_UPI = re.compile(r"\b[\w.-]{2,}@(?:ok)?[a-z]{2,12}\b(?!\.)", re.I)
_PHONE = re.compile(r"(?<!\d)(?:\+?91[ -]?)?[6-9]\d{9}(?!\d)")
_ACCOUNT = re.compile(r"\b(?:a/?c|account)(?:\s*(?:no\.?|number|#))?\s*[:\-]?\s*\d{9,18}\b", re.I)
_DOB = re.compile(r"\b(?:d\.?o\.?b\.?|date\s+of\s+birth|born\s+on)\s*[:\-]?\s*\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b", re.I)

# Order matters: longer, more specific patterns first so their digits aren't half-masked by shorter ones.
_PATTERNS = (
    (_ACCOUNT, "[ACCOUNT]"),
    (_DOB, "[DOB]"),
    (_DRIVING_LICENCE, "[LICENCE]"),
    (_AADHAAR, "[AADHAAR]"),
    (_PAN, "[PAN]"),
    (_VOTER_ID, "[VOTER_ID]"),
    (_PASSPORT, "[PASSPORT]"),
    (_EMAIL, "[EMAIL]"),
    (_UPI, "[UPI]"),
    (_PHONE, "[PHONE]"),
)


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
    if not text:
        return text, False
    found = False

    def card(m: re.Match) -> str:
        nonlocal found
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            found = True
            return "[CARD]"
        return m.group(0)

    text = _CARD.sub(card, text)
    for pattern, label in _PATTERNS:
        text, n = pattern.subn(label, text)
        found = found or n > 0
    return text, found
