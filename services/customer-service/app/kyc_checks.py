"""Digital KYC: field extraction and cross-checks for identity documents (pure functions; no I/O).

The checks help a reviewer. They never prove a document is genuine, and they never approve or reject KYC:
an admin always decides. Results:
- CHECKS_PASSED: nothing inconsistent was found;
- MANUAL_REVIEW: something is missing, unreadable or uncertain;
- FLAGGED: something contradicts the customer's profile or another account.

Data minimisation:
- The full ID number is never stored. We keep a masked form (last 4 characters) and a keyed hash (HMAC) so
  the same number on two accounts can be detected.
- OCR text is stored with ID numbers, phone numbers and e-mails masked.
- Every finding carries a customer-safe `message`. Details that would reveal other accounts are kept in
  `admin_message`, which only admins see.
"""

import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import date, datetime

from coverwise_ai.guardrails import mask_pii
from coverwise_common import config
from coverwise_common.matching import name_similarity, parse_date

PENDING, PASSED, REVIEW, FLAGGED = "PENDING", "CHECKS_PASSED", "MANUAL_REVIEW", "FLAGGED"
DISCLAIMER = (
    "Simulated KYC for a fictional demo marketplace: this is not an official government identity verification and "
    "is not connected to UIDAI, the Income Tax Department, Passport Seva or Parivahan. Automated checks only help "
    "our team review the document; they don't prove that it is authentic. Use fictional documents only."
)

DOC_TYPES = {
    "PAN": "PAN card",
    "AADHAAR": "Aadhaar card",
    "PASSPORT": "passport",
    "DRIVING_LICENCE": "driving licence",
}
ID_PATTERNS = {
    "PAN": re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b"),
    # 12 digits, optionally grouped 4-4-4, not part of a longer number (e.g. a 16-digit Virtual ID)
    "AADHAAR": re.compile(r"(?<!\d)(?<!\d )([2-9]\d{3} ?\d{4} ?\d{4})(?! ?\d)"),
    # Letter + 7 digits. OCR often doubles or lowercases the letter ("Ww9001017"), so one stray letter is allowed.
    "PASSPORT": re.compile(r"(?<![A-Za-z0-9])[A-Za-z]?([A-PR-WYa-pr-wy][1-9]\d{6})\b"),
    "DRIVING_LICENCE": re.compile(r"\b([A-Z]{2}[ -]?\d{2}[ -]?(?:19|20)\d{2}[ -]?\d{7})\b"),
}
EXPIRING = {"PASSPORT", "DRIVING_LICENCE"}

NAME_LABEL = re.compile(r"^\s*(?:full\s+)?name\s*[:\-]?\s*(.*)$", re.I)
RELATIVE = re.compile(r"father|mother|husband|wife|guardian|parent|spouse|\b[sdw]\s*/\s*o\b", re.I)
DOB_LABEL = re.compile(r"\b(?:date\s+of\s+birth|d\.?\s*o\.?\s*b\.?|birth\s*date)\b", re.I)
YOB_LABEL = re.compile(r"\byear\s+of\s+birth\b\s*[:\-]?\s*((?:19|20)\d{2})", re.I)
EXPIRY_LABEL = re.compile(r"\b(?:date\s+of\s+expiry|expiry(?:\s+date)?|valid\s+(?:till|until|upto)|validity)\b", re.I)
NOISE_LINE = re.compile(r"government|india|income\s+tax|department|authority|republic|specimen|signature", re.I)

# Verhoeff tables (Aadhaar check digit)
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(number: str) -> str:
    """Check digit to append to `number` (used to build fictional test numbers)."""
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def normalize_id(doc_type: str, raw: str) -> str:
    return re.sub(r"[\s-]", "", raw).upper()


def mask_id(doc_type: str, number: str) -> str:
    """Keep only the last 4 characters, e.g. Aadhaar 'XXXX XXXX 1234', PAN 'XXXXXX234F'."""
    if doc_type == "AADHAAR":
        return f"XXXX XXXX {number[-4:]}"
    return "X" * (len(number) - 4) + number[-4:]


def id_hash(doc_type: str, number: str) -> str:
    """Keyed hash, so a leaked database doesn't reveal ID numbers but duplicates can still be matched."""
    key = (config.env("KYC_HASH_KEY") or config.env("INTERNAL_SERVICE_TOKEN") or "").encode()
    if not key:
        raise RuntimeError("Set KYC_HASH_KEY (or INTERNAL_SERVICE_TOKEN) to hash KYC ID numbers")
    return hmac.new(key, f"{doc_type}:{number}".encode(), hashlib.sha256).hexdigest()


def mask_text(text: str) -> str:
    """OCR text as stored for reviewers: every ID number, phone, e-mail and card number masked."""
    for doc_type, pattern in ID_PATTERNS.items():
        text = pattern.sub(lambda m, t=doc_type: mask_id(t, normalize_id(t, m.group(1))), text)
    masked, _ = mask_pii(text)
    return masked


def _lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]


def _find_ids(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for doc_type, pattern in ID_PATTERNS.items():
        numbers = [normalize_id(doc_type, m) for m in pattern.findall(text)]
        if doc_type == "AADHAAR":  # 12 digits alone are common (phone + code, etc.); keep plausible ones first
            numbers.sort(key=lambda n: not verhoeff_valid(n))
        if numbers:
            found[doc_type] = list(dict.fromkeys(numbers))
    return found


def _extract_name(lines: list[str], profile_name: str) -> str | None:
    for i, line in enumerate(lines):
        m = NAME_LABEL.match(line)
        if m and not RELATIVE.search(line):
            value = m.group(1).strip(" :.-")
            if not value and i + 1 < len(lines):
                value = lines[i + 1]
            if value and not RELATIVE.search(value):
                return value[:100]
    # No label (e.g. Aadhaar): the line most like the profile name, ignoring headers and relatives' lines.
    candidates = [
        ln
        for ln in lines
        if re.fullmatch(r"[A-Za-z][A-Za-z .']{2,60}", ln) and not NOISE_LINE.search(ln) and not RELATIVE.search(ln)
    ]
    if not candidates or not profile_name:
        return None
    best = max(candidates, key=lambda c: name_similarity(profile_name, c))
    return best if name_similarity(profile_name, best) >= 0.5 else None


def _extract_dob(lines: list[str]) -> tuple[date | None, int | None]:
    for i, line in enumerate(lines):
        if DOB_LABEL.search(line):
            value = DOB_LABEL.split(line, maxsplit=1)[-1]
            parsed = parse_date(value) or (parse_date(lines[i + 1]) if i + 1 < len(lines) else None)
            if parsed:
                return parsed, parsed.year
    for line in lines:
        m = YOB_LABEL.search(line)
        if m:
            return None, int(m.group(1))
    return None, None


def _extract_expiry(lines: list[str]) -> date | None:
    for i, line in enumerate(lines):
        if EXPIRY_LABEL.search(line):
            value = EXPIRY_LABEL.split(line, maxsplit=1)[-1]
            parsed = parse_date(value) or (parse_date(lines[i + 1]) if i + 1 < len(lines) else None)
            if parsed:
                return parsed
    return None


def extract_fields(text: str, doc_type: str, profile_name: str = "") -> dict:
    lines = _lines(text)
    ids = _find_ids(text)
    dob, yob = _extract_dob(lines)
    expiry = _extract_expiry(lines) if doc_type in EXPIRING else None
    number = (ids.get(doc_type) or [None])[0]
    return {
        "id_number": number,  # full value: used for checks and hashing only, never stored or returned
        "other_id_types": sorted(t for t in ids if t != doc_type),
        "name": _extract_name(lines, profile_name),
        "date_of_birth": dob.isoformat() if dob else None,
        "year_of_birth": yob,
        "expiry_date": expiry.isoformat() if expiry else None,
    }


@dataclass
class Profile:
    full_name: str
    date_of_birth: date | None


@dataclass
class OtherSubmission:
    """Another submission to compare with: same customer (resubmission) or a different account."""

    same_user: bool
    sha256: str
    id_hash: str | None
    rejected: bool


def _finding(code: str, severity: str, message: str, admin_message: str | None = None) -> dict:
    item = {"code": code, "severity": severity, "message": message}
    if admin_message:
        item["admin_message"] = admin_message
    return item


def _age(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def check_document(
    text: str,
    doc_type: str,
    profile: Profile,
    sha256: str,
    others: list[OtherSubmission],
    notes: list[str] | None = None,
    today: date | None = None,
) -> tuple[str, dict, list[dict], str | None]:
    """Returns (status, stored_fields, findings, id_hash). stored_fields never contains the full ID number."""
    today = today or date.today()
    label = DOC_TYPES[doc_type]
    findings = [_finding("NOTE", "info", n) for n in (notes or [])]
    fields = extract_fields(text, doc_type, profile.full_name)
    number = fields.pop("id_number")
    digest = id_hash(doc_type, number) if number else None
    stored = {**fields, "id_number_masked": mask_id(doc_type, number) if number else None}

    if len(text.strip()) < 15:
        findings.append(_finding("NO_TEXT", "review", "We couldn't read text from this document."))

    # ID number
    if not number:
        if fields["other_id_types"]:
            other = DOC_TYPES[fields["other_id_types"][0]]
            findings.append(_finding("TYPE_MISMATCH", "flag", f"This looks like a {other}, but {label} was selected."))
        else:
            findings.append(_finding("MISSING_ID_NUMBER", "review", f"We couldn't find a {label} number."))
    elif doc_type == "AADHAAR" and not verhoeff_valid(number):
        findings.append(_finding("INVALID_ID_NUMBER", "flag", "The Aadhaar number's check digit is not valid."))
    elif doc_type == "PAN" and number[3] != "P":
        findings.append(_finding("PAN_NOT_INDIVIDUAL", "review", "This PAN does not look like an individual's PAN."))

    # Name
    if not fields["name"]:
        findings.append(_finding("MISSING_NAME", "review", "We couldn't read the name on the document."))
    else:
        score = name_similarity(profile.full_name, fields["name"])
        if score < 0.6:
            findings.append(
                _finding("NAME_MISMATCH", "flag", "The name on the document doesn't match your profile name.")
            )
        elif score < 0.85:
            findings.append(
                _finding("NAME_UNCERTAIN", "review", "The name on the document only partly matches your profile.")
            )

    # Date of birth
    doc_dob = date.fromisoformat(fields["date_of_birth"]) if fields["date_of_birth"] else None
    if profile.date_of_birth is None:
        findings.append(_finding("PROFILE_DOB_MISSING", "review", "Add your date of birth to your profile."))
    elif doc_dob:
        if doc_dob != profile.date_of_birth:
            findings.append(_finding("DOB_MISMATCH", "flag", "The date of birth doesn't match your profile."))
    elif fields["year_of_birth"]:
        if fields["year_of_birth"] != profile.date_of_birth.year:
            findings.append(_finding("DOB_MISMATCH", "flag", "The year of birth doesn't match your profile."))
        else:
            findings.append(
                _finding("YEAR_OF_BIRTH_ONLY", "info", "Only the year of birth is shown; it matches your profile.")
            )
    else:
        findings.append(_finding("MISSING_DOB", "review", "We couldn't read a date of birth on the document."))
    if doc_dob and _age(doc_dob, today) < 18:
        findings.append(_finding("UNDERAGE", "flag", "The date of birth shows someone under 18."))

    # Validity
    if doc_type in EXPIRING:
        if fields["expiry_date"] is None:
            findings.append(_finding("MISSING_EXPIRY", "info", f"We couldn't read the {label}'s expiry date."))
        elif date.fromisoformat(fields["expiry_date"]) < today:
            findings.append(_finding("EXPIRED", "flag", f"This {label} has expired."))

    # Duplicates (never reveal which account)
    for other in others:
        if other.sha256 == sha256 and not other.same_user:
            findings.append(
                _finding(
                    "DUPLICATE_DOCUMENT",
                    "flag",
                    "This document needs a manual check by our team.",
                    "The same file was uploaded by another account.",
                )
            )
            break
    if digest:
        for other in others:
            if other.id_hash == digest and not other.same_user and not other.rejected:
                findings.append(
                    _finding(
                        "ID_IN_USE",
                        "flag",
                        "This document needs a manual check by our team.",
                        "This ID number is on another account's KYC submission.",
                    )
                )
                break
        if any(o.same_user and o.rejected and o.sha256 == sha256 for o in others):
            findings.append(_finding("SAME_AS_REJECTED", "review", "This is the same file as a rejected submission."))

    severities = {f["severity"] for f in findings}
    status = FLAGGED if "flag" in severities else REVIEW if "review" in severities else PASSED
    return status, stored, findings, digest


def customer_findings(findings: list | None) -> list[dict]:
    """Findings without admin-only details."""
    return [{k: v for k, v in f.items() if k != "admin_message"} for f in (findings or [])]


def overall_status(latest_status: str | None, decision: str | None) -> str:
    """The customer's KYC status, from their latest submission."""
    if latest_status is None:
        return "NOT_SUBMITTED"
    if decision:
        return decision  # VERIFIED / REJECTED
    return "PENDING" if latest_status == PENDING else "UNDER_REVIEW"


def now() -> datetime:
    from datetime import UTC

    return datetime.now(UTC)
