"""Field extraction and consistency checks for claim documents (pure functions; no I/O).

These checks only help reviewers. They can't prove a document is genuine, and they never approve or
reject a claim. The result is one of:
- CHECKS_PASSED: nothing inconsistent was found;
- MANUAL_REVIEW: information is missing or unreadable;
- FLAGGED: something contradicts the claim, the policy or another document.
Every finding carries a plain-language reason.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from difflib import SequenceMatcher

PASSED, REVIEW, FLAGGED, PENDING = "CHECKS_PASSED", "MANUAL_REVIEW", "FLAGGED", "PENDING"
DISCLAIMER = "Automated checks support manual review; they do not prove that a document is authentic."

MONTHS = {
    m: i
    for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)
}
_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
_CUR = r"(?:rs\.?|inr|₹)?\s*"
_SEP = r"\s*[:#\-]?\s*"

INVOICE_RE = re.compile(
    r"\b(?:invoice|bill|receipt)\s*(?:no\.?|number|num|#)" + _SEP + r"([A-Z0-9][A-Z0-9\-/]{2,30})", re.I
)
DATE_LABEL_RE = re.compile(
    r"\b(?:invoice|bill|receipt|issue|issued)?\s*date(?:\s+of\s+\w+)?" + _SEP + r"(.{6,24})", re.I
)
SPECIFIC_DATE_RE = re.compile(r"invoice|bill|receipt|issue", re.I)
BIRTH_RE = re.compile(r"birth|dob", re.I)
AMOUNT_LABELS = [  # most specific first
    r"grand\s+total",
    r"net\s+(?:amount|payable)",
    r"total\s+amount\s+(?:payable|due)?",
    r"amount\s+(?:payable|due)",
    r"total\s+billed(?:\s+amount)?",
    r"billed\s+amount",
    r"total",
]
NAME_RE = re.compile(
    r"\b(?:patient\s+name|patient|insured\s+name|name\s+of\s+(?:the\s+)?(?:insured|patient)|customer\s+name|"
    r"billed\s+to|policy\s*holder|passenger\s+name|owner\s+name)" + _SEP + r"([A-Za-z][A-Za-z .']{2,60})",
    re.I,
)
PROVIDER_LABEL_RE = re.compile(
    r"\b(?:hospital|clinic|provider|service\s+provider|garage|workshop|issued\s+by|facility)\s*(?:name)?\s*[:\-]\s*"
    r"([A-Za-z0-9][A-Za-z0-9 &.,'()\-]{2,80})",
    re.I,
)
PROVIDER_WORDS = re.compile(
    r"\b(hospital|clinic|medical\s+cent(?:re|er)|nursing\s+home|diagnostics?|healthcare|pharmacy|garage|motors|"
    r"auto\s+works|airlines?|travels?)\b",
    re.I,
)
# Fields expected per document type; missing ones send the document to manual review.
REQUIRED_FIELDS = {
    "invoice": ("name", "invoice_number", "date", "amount", "provider"),
    "hospital_bill": ("name", "invoice_number", "date", "amount", "provider"),
    "repair_estimate": ("name", "date", "amount", "provider"),
    "discharge_summary": ("name", "date", "provider"),
    "prescription": ("name", "date", "provider"),
    "police_report": ("date",),
    "other": (),
}
FIELD_LABELS = {
    "name": "customer or patient name",
    "invoice_number": "invoice number",
    "date": "document date",
    "amount": "billed amount",
    "provider": "hospital or service provider name",
}


@dataclass
class ClaimContext:
    """What the document is checked against: claim, policy and customer details."""

    insured_name: str
    nominee_name: str | None
    incident_date: date
    amount_claimed: float
    sum_insured: float
    policy_start: date | None
    policy_end: date | None
    claim_type: str
    today: date = field(default_factory=date.today)


@dataclass
class OtherDocument:
    """A document already on file (any claim) used for duplicate detection."""

    claim_id: int
    same_user: bool
    sha256: str
    invoice_number: str | None
    provider: str | None


def _norm(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\r", ""))


def parse_amount(raw: str) -> float | None:
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    return value if 0 < value < 1_000_000_000 else None


def parse_date(raw: str) -> date | None:
    raw = raw.strip().lower()
    m = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", raw)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b", raw)  # Indian format: day first
        if m:
            d, mo, y = map(int, m.groups())
        else:
            m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([a-z]{3})[a-z]*\.?[\s\-,]+(\d{4})\b", raw)
            if m:
                d, mo, y = int(m.group(1)), MONTHS.get(m.group(2)), int(m.group(3))
            else:
                m = re.search(r"\b([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", raw)
                if not m:
                    return None
                mo, d, y = MONTHS.get(m.group(1)), int(m.group(2)), int(m.group(3))
    if not mo:
        return None
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _clean_value(value: str) -> str:
    value = re.split(
        r"\s{2,}|\t|\b(?:age|gender|sex|date|bill|invoice|ip\s*no|uhid|mobile|phone)\b", value, flags=re.I
    )[0]
    return value.strip(" .,:-'")


def extract_fields(text: str) -> dict:
    """Best-effort extraction. Every field may be None."""
    text = _norm(text)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    fields: dict = {"name": None, "invoice_number": None, "date": None, "amount": None, "provider": None}

    m = NAME_RE.search(text)
    if m:
        fields["name"] = _clean_value(m.group(1)) or None

    m = INVOICE_RE.search(text)
    if m:
        fields["invoice_number"] = m.group(1).upper().strip("-/")

    # Invoice/bill dates first, then any other "date" label. Never a date of birth.
    matches = sorted(DATE_LABEL_RE.finditer(text), key=lambda m: not SPECIFIC_DATE_RE.search(m.group(0)))
    for m in matches:
        if BIRTH_RE.search(m.group(0)):
            continue
        parsed = parse_date(m.group(1))
        if parsed:
            fields["date"] = parsed.isoformat()
            break

    for label in AMOUNT_LABELS:
        found = [parse_amount(a) for a in re.findall(r"\b" + label + _SEP + _CUR + _NUM, text, re.I)]
        found = [a for a in found if a]
        if found:
            fields["amount"] = max(found)
            break

    m = PROVIDER_LABEL_RE.search(text)
    if m:
        fields["provider"] = _clean_value(m.group(1)) or None
    else:
        for line in lines[:8]:  # letterheads: provider name near the top
            if PROVIDER_WORDS.search(line) and len(line) <= 80:
                fields["provider"] = line.strip(" .,:-")
                break
    return fields


TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "kumari", "master"}


def _token_score(x: str, y: str) -> float:
    if len(x) == 1 or len(y) == 1:  # an initial matches a name starting with that letter
        return 0.9 if x[0] == y[0] else 0.0
    return SequenceMatcher(None, x, y).ratio()


def name_similarity(a: str, b: str) -> float:
    """0..1, ignoring order and titles. Every part of the shorter name must match a part of the other.

    'Mrs. A. Verma' vs 'Asha Verma' scores 0.9, and 'Asha Varma' (an OCR slip) 0.8. 'Ravi Verma' vs
    'Asha Verma' scores low, because sharing a surname isn't enough.
    """
    ta = [t for t in re.findall(r"[a-z]+", a.lower()) if t not in TITLES]
    tb = [t for t in re.findall(r"[a-z]+", b.lower()) if t not in TITLES]
    if not ta or not tb:
        return 0.0
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return min(max(_token_score(x, y) for y in long_) for x in short)


def _finding(code: str, severity: str, message: str) -> dict:
    return {"code": code, "severity": severity, "message": message}


def check_document(
    text: str,
    doc_type: str,
    ctx: ClaimContext,
    sha256: str,
    others: list[OtherDocument],
    notes: list[str] | None = None,
) -> tuple[str, dict, list[dict]]:
    """Returns (status, extracted_fields, findings)."""
    findings = [_finding("NOTE", "info", n) for n in (notes or [])]
    if len(re.sub(r"\s", "", text)) < 20:
        findings.append(
            _finding("NO_TEXT", "review", "No readable text was found. Please review the document manually.")
        )
        return REVIEW, dict.fromkeys(FIELD_LABELS), findings

    fields = extract_fields(text)
    for key in REQUIRED_FIELDS.get(doc_type, ()):
        if not fields.get(key):
            findings.append(_finding("MISSING_" + key.upper(), "review", f"Could not find the {FIELD_LABELS[key]}."))

    if fields["name"]:
        candidates = [ctx.insured_name] + ([ctx.nominee_name] if ctx.nominee_name else [])
        best = max(name_similarity(fields["name"], c) for c in candidates if c)
        if best < 0.6:
            findings.append(
                _finding(
                    "NAME_MISMATCH",
                    "flag",
                    f"Name on the document ('{fields['name']}') does not match "
                    f"the insured person ('{ctx.insured_name}').",
                )
            )

    if fields["date"]:
        doc_date = date.fromisoformat(fields["date"])
        if doc_date > ctx.today:
            findings.append(_finding("FUTURE_DATE", "flag", f"Document date {doc_date} is in the future."))
        elif doc_date < ctx.incident_date and doc_type in (
            "invoice",
            "hospital_bill",
            "discharge_summary",
            "repair_estimate",
            "prescription",
        ):
            findings.append(
                _finding(
                    "DATE_BEFORE_INCIDENT",
                    "flag",
                    f"Document date {doc_date} is before the incident date {ctx.incident_date}.",
                )
            )
        if ctx.policy_start and doc_date < ctx.policy_start:
            findings.append(
                _finding(
                    "DATE_BEFORE_POLICY",
                    "flag",
                    f"Document date {doc_date} is before the policy start ({ctx.policy_start}).",
                )
            )

    if fields["amount"] and fields["amount"] > ctx.sum_insured:
        findings.append(
            _finding(
                "AMOUNT_ABOVE_SUM_INSURED",
                "flag",
                f"Billed amount ₹{fields['amount']:,.2f} is more than "
                f"the policy's sum insured ₹{ctx.sum_insured:,.0f}.",
            )
        )

    for other in others:
        where = "this customer's other claim" if other.same_user else "another customer's claim"
        if other.sha256 == sha256:
            findings.append(_finding("DUPLICATE_FILE", "flag", f"The same file was already submitted with {where}."))
            break
    if fields["invoice_number"]:
        for other in others:
            if other.invoice_number and other.invoice_number == fields["invoice_number"] and other.sha256 != sha256:
                same_provider = not (fields["provider"] and other.provider) or (
                    SequenceMatcher(None, fields["provider"].lower(), other.provider.lower()).ratio() > 0.7
                )
                if same_provider:
                    where = "this customer's other claim" if other.same_user else "another customer's claim"
                    findings.append(
                        _finding(
                            "DUPLICATE_INVOICE",
                            "flag",
                            f"Invoice number {fields['invoice_number']} already appears in a document for {where}.",
                        )
                    )
                    break

    severities = {f["severity"] for f in findings}
    status = FLAGGED if "flag" in severities else REVIEW if "review" in severities else PASSED
    return status, fields, findings


def claim_summary(amount_claimed: float, documents: list[dict]) -> dict:
    """Claim-level view over all documents: overall status and billed total vs. claimed amount."""
    statuses = [d["verification_status"] for d in documents]
    billed = [
        d["extracted"]["amount"]
        for d in documents
        if d.get("extracted")
        and d["extracted"].get("amount")
        and d.get("doc_type") in ("invoice", "hospital_bill", "repair_estimate")
    ]
    total = round(sum(billed), 2) if billed else None
    notes = []
    if total is not None and total + 0.01 < amount_claimed:
        notes.append(f"Billed documents total ₹{total:,.2f}, less than the claimed ₹{amount_claimed:,.2f}.")
    if not documents:
        overall = "NO_DOCUMENTS"
    elif PENDING in statuses:
        overall = PENDING
    elif FLAGGED in statuses or notes:
        overall = FLAGGED
    elif REVIEW in statuses:
        overall = REVIEW
    else:
        overall = PASSED
    return {
        "overall": overall,
        "documents": len(documents),
        "billed_total": total,
        "amount_claimed": amount_claimed,
        "notes": notes,
        "disclaimer": DISCLAIMER,
    }


def now() -> datetime:
    from datetime import UTC

    return datetime.now(UTC)
