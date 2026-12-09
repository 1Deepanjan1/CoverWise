"""Deterministic, explainable fraud-risk scorer for claims (advisory only).

Pure functions over plain data: no database, no network, no AI, no randomness. The same inputs always give the same
score, so every result can be explained and re-checked. The model in agent-service only rephrases these results; it
never adds or changes a signal, a number or the band.

What it never does:
- change a claim, a document, a policy or a payment (it only returns data; tests check this);
- approve, reject or delay a claim: the band is a prompt for a person to look closer;
- use protected or proxy attributes (gender, religion, caste, age, address, location, names). Inputs are claim facts,
  stored document check results, claim history counts, policy dates and amounts, and KYC status counts only.

Signals and points (weights version ``fraud-v1``; documented in ARCHITECTURE section 21.5):

Points per signal (code: points - triggered when):
- documents: DUPLICATE_FILE_OTHER_CUSTOMER 65 / DUPLICATE_INVOICE_OTHER_CUSTOMER 65 - the same file, or the same
  invoice number from the same provider, is in another customer's claim; DUPLICATE_FILE_SAME_CUSTOMER 45 /
  DUPLICATE_INVOICE_SAME_CUSTOMER 45 - the same in this customer's other claim (alone MEDIUM; with any other
  20-point signal HIGH); DOCUMENT_DATE_BEFORE_POLICY 25;
  DOCUMENT_REJECTED_BY_REVIEWER 25; DOCUMENT_NAME_MISMATCH 20; DOCUMENT_DATE_INCONSISTENT 15 (future date or before
  the incident); NO_SUPPORTING_DOCUMENTS 5.
- timing: EARLY_CLAIM 20 / 10 - incident within 30 / 31-60 days of the policy start.
- history: FREQUENT_CLAIMS 10 / 20 / 30 - 2 / 3 / 4+ other claims by the customer in the 12 months before;
  PRIOR_REJECTED_CLAIMS 10 - an earlier claim was rejected.
- amounts: CLAIM_EXCEEDS_BILLED 20 / 30 - claimed more than 110% / 150% of the billed total; AMOUNT_NEAR_SUM_INSURED 15
  - claimed at least 90% of the sum insured; BILLED_ABOVE_SUM_INSURED 15 - a bill exceeds the sum insured.
- identity: KYC_IDENTITY_SHARED 35 - the customer's ID number or KYC file is on another account; KYC_REJECTED 15;
  KYC_NOT_VERIFIED 5.

Score = sum of triggered points, capped at 100. Bands: LOW 0-34, MEDIUM 35-64, HIGH 65-100. A duplicate document
across customers is HIGH on its own; any single other signal is at most MEDIUM.
"""

from __future__ import annotations

from datetime import date, datetime
from difflib import SequenceMatcher

from . import verification

WEIGHTS_VERSION = "fraud-v1"
MAX_SCORE = 100
BANDS = (("HIGH", 65), ("MEDIUM", 35), ("LOW", 0))
DISCLAIMER = (
    "Advisory risk indicators for a reviewer. The score is not proof of fraud, never approves, rejects or delays a "
    "claim, and is never shown to the customer."
)
BILL_TYPES = ("invoice", "hospital_bill", "repair_estimate")
CATEGORIES = ("documents", "timing", "history", "amounts", "identity")

# code -> (category, title, next step for the reviewer). Next steps are checks to make, never a decision.
SIGNALS: dict[str, tuple[str, str, str]] = {
    "DUPLICATE_FILE_OTHER_CUSTOMER": (
        "documents",
        "Same file used in another customer's claim",
        "Compare both documents and confirm the bill directly with the provider before deciding.",
    ),
    "DUPLICATE_INVOICE_OTHER_CUSTOMER": (
        "documents",
        "Same invoice number in another customer's claim",
        "Confirm with the provider who the invoice was issued to before deciding.",
    ),
    "DUPLICATE_FILE_SAME_CUSTOMER": (
        "documents",
        "Same file reused from the customer's other claim",
        "Check whether the other claim already covered this bill and ask the customer to explain the reuse.",
    ),
    "DUPLICATE_INVOICE_SAME_CUSTOMER": (
        "documents",
        "Same invoice number in the customer's other claim",
        "Check whether the other claim already covered this invoice.",
    ),
    "DOCUMENT_DATE_BEFORE_POLICY": (
        "documents",
        "Document dated before the policy started",
        "Check whether the treatment began before the cover started (waiting period or pre-existing condition).",
    ),
    "DOCUMENT_REJECTED_BY_REVIEWER": (
        "documents",
        "A reviewer rejected one of the documents",
        "Ask the customer for a valid replacement of the rejected document.",
    ),
    "DOCUMENT_NAME_MISMATCH": (
        "documents",
        "Name on a document does not match the insured person",
        "Confirm the patient on the document is the insured person or a covered family member.",
    ),
    "DOCUMENT_DATE_INCONSISTENT": (
        "documents",
        "Document date does not fit the incident",
        "Ask for the original or a corrected document with the right date.",
    ),
    "NO_SUPPORTING_DOCUMENTS": (
        "documents",
        "No supporting documents",
        "Ask the customer to upload the bills or medical reports for this claim.",
    ),
    "EARLY_CLAIM": (
        "timing",
        "Claim soon after the policy started",
        "Check the plan's waiting period and whether the condition existed before the policy started.",
    ),
    "FREQUENT_CLAIMS": (
        "history",
        "Unusually frequent claims",
        "Review the customer's recent claims together for repeated incidents or overlapping bills.",
    ),
    "PRIOR_REJECTED_CLAIMS": (
        "history",
        "Earlier claim was rejected",
        "Read why the earlier claim was rejected and check this claim for the same issue.",
    ),
    "CLAIM_EXCEEDS_BILLED": (
        "amounts",
        "Claimed amount is higher than the bills",
        "Ask for bills that cover the difference before settling more than the documented total.",
    ),
    "AMOUNT_NEAR_SUM_INSURED": (
        "amounts",
        "Claimed amount close to the sum insured",
        "Check that the itemised bill supports an amount this close to the policy limit.",
    ),
    "BILLED_ABOVE_SUM_INSURED": (
        "amounts",
        "A bill is larger than the sum insured",
        "Check which part of the bill the policy covers; the payable amount cannot exceed the sum insured.",
    ),
    "KYC_IDENTITY_SHARED": (
        "identity",
        "Identity document shared with another account",
        "Review the customer's KYC submission: the ID number or file also appears on another account.",
    ),
    "KYC_REJECTED": (
        "identity",
        "Customer's KYC was rejected",
        "Check the KYC queue for why the customer's identity check was rejected.",
    ),
    "KYC_NOT_VERIFIED": (
        "identity",
        "Customer's KYC not verified yet",
        "Check the customer's KYC status in the KYC queue.",
    ),
}

BAND_ACTIONS = {
    "LOW": "No strong fraud indicators. Continue the normal review.",
    "MEDIUM": "Check the flagged items before deciding.",
    "HIGH": "Verify every flagged item before deciding, and consider asking a second reviewer.",
}
ADVISORY_ACTION = "The score is advisory: decide on the evidence, not on the score."


def _d(value) -> date | None:
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value)[:10])


def _money(value) -> str:
    return f"₹{value:,.0f}"


def band_for(score: int) -> str:
    return next(name for name, low in BANDS if score >= low)


def severity_for(points: int) -> str:
    return "high" if points >= 40 else "medium" if points >= 20 else "low"


def _same_provider(a: str | None, b: str | None) -> bool:
    return not (a and b) or SequenceMatcher(None, a.lower(), b.lower()).ratio() > 0.7


def _norm_invoice(value: str | None) -> str | None:
    return "".join(str(value).split()).upper() if value else None


class _Signals:
    def __init__(self):
        self.items: dict[str, dict] = {}

    def add(self, code: str, points: int, reason: str, evidence: list[dict]) -> None:
        category, title, next_step = SIGNALS[code]
        if code in self.items:  # one signal per code; more matches add evidence, not points
            self.items[code]["evidence"] += evidence
            return
        self.items[code] = {
            "code": code,
            "category": category,
            "title": title,
            "points": points,
            "severity": severity_for(points),
            "reason": reason,
            "evidence": evidence,
            "next_step": next_step,
        }


def _documents(sig: _Signals, claim: dict, documents: list[dict], others: list[dict]) -> None:
    if not documents:
        sig.add(
            "NO_SUPPORTING_DOCUMENTS",
            5,
            "No bill or medical report has been uploaded for this claim.",
            [{"type": "claim", "ref": claim.get("claim_number"), "detail": "0 supporting documents"}],
        )
        return
    for doc in documents:
        extracted = doc.get("extracted") or {}
        ref = {"type": "document", "ref": doc["id"], "detail": f"{doc.get('doc_type', 'document')} #{doc['id']}"}
        file_matches = [o for o in others if o.get("sha256") and o["sha256"] == doc.get("sha256")]
        for scope, code in ((False, "DUPLICATE_FILE_OTHER_CUSTOMER"), (True, "DUPLICATE_FILE_SAME_CUSTOMER")):
            hits = [o for o in file_matches if bool(o.get("same_customer")) == scope]
            if hits:
                where = "the customer's other claim" if scope else "another customer's claim"
                sig.add(
                    code,
                    45 if scope else 65,
                    f"Document #{doc['id']} is the same file as a document in {where} "
                    f"({', '.join(sorted({h['claim_number'] for h in hits}))}).",
                    [ref] + [{"type": "claim", "ref": h["claim_number"], "detail": "same file"} for h in hits],
                )
        number = _norm_invoice(extracted.get("invoice_number"))
        if number:
            inv = [
                o
                for o in others
                if _norm_invoice(o.get("invoice_number")) == number
                and o.get("sha256") != doc.get("sha256")
                and _same_provider(extracted.get("provider"), o.get("provider"))
            ]
            for scope, code in ((False, "DUPLICATE_INVOICE_OTHER_CUSTOMER"), (True, "DUPLICATE_INVOICE_SAME_CUSTOMER")):
                hits = [o for o in inv if bool(o.get("same_customer")) == scope]
                if hits:
                    where = "the customer's other claim" if scope else "another customer's claim"
                    sig.add(
                        code,
                        45 if scope else 65,
                        f"Invoice {extracted['invoice_number']} on document #{doc['id']} also appears in {where} "
                        f"({', '.join(sorted({h['claim_number'] for h in hits}))}).",
                        [ref]
                        + [{"type": "claim", "ref": h["claim_number"], "detail": "same invoice number"} for h in hits],
                    )
        codes = {f.get("code") for f in doc.get("findings") or []}
        finding = {"type": "finding", "ref": doc["id"], "detail": ""}
        if "DATE_BEFORE_POLICY" in codes:
            sig.add(
                "DOCUMENT_DATE_BEFORE_POLICY",
                25,
                f"Document #{doc['id']} is dated {extracted.get('date') or 'before the cover'}, before the policy "
                "started.",
                [{**finding, "detail": "DATE_BEFORE_POLICY"}],
            )
        if codes & {"DATE_BEFORE_INCIDENT", "FUTURE_DATE"}:
            which = "in the future" if "FUTURE_DATE" in codes else "before the incident date"
            sig.add(
                "DOCUMENT_DATE_INCONSISTENT",
                15,
                f"Document #{doc['id']} is dated {which}.",
                [{**finding, "detail": ", ".join(sorted(codes & {"DATE_BEFORE_INCIDENT", "FUTURE_DATE"}))}],
            )
        if "NAME_MISMATCH" in codes:  # the reason never repeats the names themselves
            sig.add(
                "DOCUMENT_NAME_MISMATCH",
                20,
                f"The name on document #{doc['id']} does not match the insured person.",
                [{**finding, "detail": "NAME_MISMATCH"}],
            )
        if doc.get("review_decision") == "REJECTED":
            sig.add(
                "DOCUMENT_REJECTED_BY_REVIEWER",
                25,
                f"A reviewer rejected document #{doc['id']}.",
                [{**ref, "detail": f"{ref['detail']} rejected by a reviewer"}],
            )


def _timing(sig: _Signals, claim: dict, policy: dict) -> None:
    start, incident, filed = _d(policy.get("start_date")), _d(claim.get("incident_date")), _d(claim.get("created_at"))
    if not (start and incident):
        return
    days = (incident - start).days
    if 0 <= days <= 60:
        filed_text = f", filed {(filed - start).days} days after" if filed else ""
        sig.add(
            "EARLY_CLAIM",
            20 if days <= 30 else 10,
            f"The incident happened {days} days after the policy started on {start.isoformat()}{filed_text}.",
            [{"type": "policy", "ref": policy.get("policy_number"), "detail": f"start date {start.isoformat()}"}],
        )


def _history(sig: _Signals, claim: dict, prior: list[dict], today: date) -> None:
    ref_day = _d(claim.get("created_at")) or today
    recent = [p for p in prior if _d(p.get("created_at")) and 0 <= (ref_day - _d(p["created_at"])).days <= 365]
    if len(recent) >= 2:
        points = 30 if len(recent) >= 4 else 20 if len(recent) == 3 else 10
        sig.add(
            "FREQUENT_CLAIMS",
            points,
            f"The customer filed {len(recent)} other claims in the 12 months before this one.",
            [{"type": "claim", "ref": p["claim_number"], "detail": p.get("status") or ""} for p in recent],
        )
    rejected = [p for p in prior if p.get("status") == "REJECTED"]
    if rejected:
        sig.add(
            "PRIOR_REJECTED_CLAIMS",
            10,
            f"{len(rejected)} earlier claim(s) by the customer were rejected.",
            [{"type": "claim", "ref": p["claim_number"], "detail": "REJECTED"} for p in rejected],
        )


def _amounts(sig: _Signals, claim: dict, documents: list[dict], policy: dict | None) -> None:
    amount = float(claim.get("amount_claimed") or 0)
    billed = verification.claim_summary(amount, documents)["billed_total"]  # existing claim-level summary
    if billed and amount > billed * 1.10:
        sig.add(
            "CLAIM_EXCEEDS_BILLED",
            30 if amount > billed * 1.5 else 20,
            f"The claim is for {_money(amount)} but the bills total {_money(billed)} "
            f"({amount / billed * 100:.0f}% of the billed amount).",
            [{"type": "document", "ref": d["id"], "detail": f"billed {_money(d['extracted']['amount'])}"}
             for d in documents
             if (d.get("extracted") or {}).get("amount") and d.get("doc_type") in BILL_TYPES],
        )  # fmt: skip
    if policy and policy.get("sum_insured"):
        insured = float(policy["sum_insured"])
        if amount >= 0.9 * insured:
            sig.add(
                "AMOUNT_NEAR_SUM_INSURED",
                15,
                f"The claim is for {_money(amount)}, {amount / insured * 100:.0f}% of the {_money(insured)} sum "
                "insured.",
                [{"type": "policy", "ref": policy.get("policy_number"), "detail": f"sum insured {_money(insured)}"}],
            )
    for doc in documents:
        if any(f.get("code") == "AMOUNT_ABOVE_SUM_INSURED" for f in doc.get("findings") or []):
            sig.add(
                "BILLED_ABOVE_SUM_INSURED",
                15,
                f"Document #{doc['id']} bills more than the policy's sum insured.",
                [{"type": "finding", "ref": doc["id"], "detail": "AMOUNT_ABOVE_SUM_INSURED"}],
            )


def _identity(sig: _Signals, kyc: dict) -> None:
    shared = int(kyc.get("id_shared_with_accounts") or 0) + int(kyc.get("file_shared_with_accounts") or 0)
    if shared:
        sig.add(
            "KYC_IDENTITY_SHARED",
            35,
            f"The customer's ID document or number also appears on {shared} other account(s).",
            [{"type": "kyc", "ref": kyc.get("user_id"), "detail": ", ".join(kyc.get("latest_finding_codes") or [])}],
        )
    status = kyc.get("status")
    if status == "REJECTED":
        sig.add("KYC_REJECTED", 15, "The customer's latest KYC submission was rejected.", [
            {"type": "kyc", "ref": kyc.get("user_id"), "detail": "REJECTED"}
        ])  # fmt: skip
    elif status != "VERIFIED":
        sig.add("KYC_NOT_VERIFIED", 5, f"The customer's KYC status is {str(status).replace('_', ' ').lower()}.", [
            {"type": "kyc", "ref": kyc.get("user_id"), "detail": str(status)}
        ])  # fmt: skip


def assess(
    claim: dict,
    documents: list[dict],
    others: list[dict],
    prior_claims: list[dict],
    policy: dict | None,
    kyc: dict | None,
    today: date | None = None,
) -> dict:
    """Score one claim.

    claim:        id, claim_number, incident_date, amount_claimed, created_at (dates as date or ISO text)
    documents:    the claim's documents: id, doc_type, sha256, review_decision, verification_status, extracted
                  (invoice_number, amount, provider, date), findings ([{code}]) - the stored check results
    others:       documents of OTHER claims that could match: claim_number, same_customer, sha256, invoice_number,
                  provider
    prior_claims: the customer's other claims: claim_number, status, created_at
    policy:       start_date, end_date, sum_insured, policy_number - or None when unavailable
    kyc:          the customer-service kyc-signals result - or None when unavailable
    """
    today = today or date.today()
    sig = _Signals()
    _documents(sig, claim, documents, others)
    _history(sig, claim, prior_claims, today)
    if policy:
        _timing(sig, claim, policy)
    _amounts(sig, claim, documents, policy)
    if kyc:
        _identity(sig, kyc)

    signals = sorted(sig.items.values(), key=lambda s: (-s["points"], s["code"]))
    score = min(MAX_SCORE, sum(s["points"] for s in signals))
    band = band_for(score)
    unavailable = [name for name, value in (("policy", policy), ("kyc", kyc)) if value is None]
    actions = [BAND_ACTIONS[band]]
    for s in signals:
        if s["next_step"] not in actions:
            actions.append(s["next_step"])
    if unavailable:
        actions.append(f"Some inputs were unavailable ({', '.join(unavailable)}): check them manually.")
    actions.append(ADVISORY_ACTION)
    triggered = {s["code"] for s in signals}
    skipped = {"policy": ("timing", "AMOUNT_NEAR_SUM_INSURED"), "kyc": ("identity",)}
    return {
        "claim_id": claim.get("id"),
        "claim_number": claim.get("claim_number"),
        "score": score,
        "max_score": MAX_SCORE,
        "band": band,
        "signals": signals,
        "checks": [
            {
                "code": code,
                "category": category,
                "triggered": code in triggered,
                "available": not any(category in skipped[name] or code in skipped[name] for name in unavailable),
            }
            for code, (category, _t, _n) in SIGNALS.items()
        ],
        "categories": {c: sum(s["points"] for s in signals if s["category"] == c) for c in CATEGORIES},
        "unavailable": unavailable,
        "recommended_actions": actions,
        "weights_version": WEIGHTS_VERSION,
        "bands": {name: low for name, low in BANDS},
        "advisory": True,
        "disclaimer": DISCLAIMER,
    }
