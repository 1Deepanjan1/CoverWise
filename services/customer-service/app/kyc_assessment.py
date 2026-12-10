"""Deterministic, advisory KYC assessment for the admin (P2 KYC Verification Agent). Version: ``RULES_VERSION``.

Built only from what the existing automatic checks (``kyc_checks.check_document``) already stored for a submission,
plus counts of other accounts that share the same file or ID number. It never re-runs OCR, never sees the document
text, names, dates of birth or ID numbers, and never says which other account is involved. It does not change any
record: a person decides on the existing KYC review endpoint.

Outputs
- status:  ASSESSED, or CHECKS_PENDING (checks still running) / MANUAL_CHECK (checks could not run or the document
           could not be read). The last two carry no note: the admin checks the document by hand.
- note:    LOOKS_CONSISTENT  - only informational findings and no identity risk;
           NEEDS_ATTENTION   - something to confirm (mismatch, missing field, identity risk MEDIUM);
           LIKELY_INVALID    - the document itself fails a hard check (invalid or wrong ID number, expired, under 18)
                               or identity risk is HIGH.
- identity risk band (duplicate identity indicators):
           HIGH   - the ID number AND the file are on other accounts, or either is shared and the customer has a
                    rejected submission;
           MEDIUM - the ID number or the file is on another account, or two or more rejected submissions, or the
                    same file as a rejected submission;
           LOW    - none of these, and the ID number was read and compared with other accounts;
           NOT_CHECKED - none of these, but the ID number could not be read (MISSING_ID_NUMBER, NO_TEXT or
                    CHECK_FAILED), so it was never compared with other accounts. Only the file was compared. Any
                    positive indicator (shared file, rejected submissions) still gives MEDIUM or HIGH as above.
- reasons (one per finding, each cited to the finding code), missing information and next steps for the admin.
"""

RULES_VERSION = "kyc-v1"
NOTES = ("LOOKS_CONSISTENT", "NEEDS_ATTENTION", "LIKELY_INVALID")
DISCLAIMER = (
    "Advisory note from automatic checks. It does not verify or reject anyone: decide on the evidence with the "
    "existing KYC review."
)

# code -> (category, admin-facing reason, next step, hard failure)
RULES: dict[str, tuple[str, str, str, bool]] = {
    "INVALID_ID_NUMBER": (
        "validity",
        "The ID number's check digit is not valid.",
        "Compare the number on the document with the image; ask for a clearer copy if it may be an OCR error.",
        True,
    ),
    "TYPE_MISMATCH": (
        "validity",
        "The document looks like a different ID type from the one selected.",
        "Check which document was uploaded; ask the customer to resubmit with the right type.",
        True,
    ),
    "PAN_NOT_INDIVIDUAL": (
        "validity",
        "The PAN format is not an individual's PAN.",
        "Confirm the PAN belongs to the customer, not a company or trust.",
        False,
    ),
    "UNDERAGE": (
        "validity",
        "The date of birth on the document is under 18.",
        "Check the date of birth against the profile; policies need an adult holder.",
        True,
    ),
    "EXPIRED": (
        "expiry",
        "The document has expired.",
        "Ask the customer for a valid, unexpired document.",
        True,
    ),
    "MISSING_EXPIRY": (
        "expiry",
        "The expiry date could not be read.",
        "Read the expiry date on the image.",
        False,
    ),
    "NAME_MISMATCH": (
        "match",
        "The name on the document does not match the profile name.",
        "Compare the name on the image with the profile; ask about name changes or spelling.",
        False,
    ),
    "NAME_UNCERTAIN": (
        "match",
        "The name on the document only partly matches the profile name.",
        "Check initials, order and spelling of the name on the image.",
        False,
    ),
    "DOB_MISMATCH": (
        "match",
        "The date of birth does not match the profile.",
        "Compare the date of birth on the image with the profile.",
        False,
    ),
    "YEAR_OF_BIRTH_ONLY": (
        "match",
        "Only the year of birth is printed; it matches the profile.",
        "No action needed beyond the normal review.",
        False,
    ),
    "DUPLICATE_DOCUMENT": (
        "duplicates",
        "The same file was uploaded by another account.",
        "Treat as a possible shared or copied document; check the image carefully and consider a fraud screen.",
        False,
    ),
    "ID_IN_USE": (
        "duplicates",
        "This ID number is on another account's KYC submission.",
        "Check for a duplicate account or misuse of someone's ID before deciding.",
        False,
    ),
    "SAME_AS_REJECTED": (
        "duplicates",
        "This is the same file as one of the customer's rejected submissions.",
        "Read the earlier rejection reason before deciding.",
        False,
    ),
    "MISSING_ID_NUMBER": (
        "missing",
        "The ID number could not be read.",
        "Read the number on the image, or ask for a clearer copy.",
        False,
    ),
    "MISSING_NAME": (
        "missing",
        "The name could not be read.",
        "Read the name on the image, or ask for a clearer copy.",
        False,
    ),
    "MISSING_DOB": (
        "missing",
        "The date of birth could not be read.",
        "Read the date of birth on the image, or ask for a clearer copy.",
        False,
    ),
    "PROFILE_DOB_MISSING": (
        "missing",
        "The customer's profile has no date of birth to compare with.",
        "Ask the customer to add their date of birth to the profile.",
        False,
    ),
    "NO_TEXT": (
        "missing",
        "No text could be read from the document.",
        "Check the image by hand, or ask for a clearer scan.",
        False,
    ),
    "CHECK_FAILED": (
        "missing",
        "The automatic checks could not run.",
        "Check the document by hand; it can also be re-checked from the KYC queue.",
        False,
    ),
}
MISSING_INFO = {
    "MISSING_ID_NUMBER": "ID number not readable",
    "MISSING_NAME": "name not readable",
    "MISSING_DOB": "date of birth not readable",
    "MISSING_EXPIRY": "expiry date not readable",
    "PROFILE_DOB_MISSING": "date of birth missing from the customer's profile",
    "NO_TEXT": "no readable text",
}
NOTE_ACTIONS = {
    "LOOKS_CONSISTENT": "The automatic checks found nothing to follow up; confirm the image matches before deciding.",
    "NEEDS_ATTENTION": "Confirm each listed item on the document image before deciding.",
    "LIKELY_INVALID": "The document fails a hard check: confirm it on the image; a new document is likely needed.",
}
HIGH_IDENTITY_ACTION = (
    "Identity risk is high (the ID number or file is on other accounts): confirm who the document belongs to before "
    "deciding."
)
MANUAL_ACTION = "Automatic checks did not produce a usable result: check the document by hand."
PENDING_ACTION = "Automatic checks are still running: run the AI review again once they finish."
ADVISORY_ACTION = "This note is advisory: decide on the evidence with the existing KYC review."
SEVERITY = {"flag": "high", "review": "medium", "info": "low"}
ID_UNREAD_CODES = ("MISSING_ID_NUMBER", "NO_TEXT", "CHECK_FAILED")
ID_NOT_CHECKED_REASON = (
    "identity check incomplete: the ID number could not be read, so it was not compared with other accounts "
    "(only the uploaded file was compared, and it matched no other account)"
)
ID_NOT_CHECKED_ACTION = (
    "Identity check incomplete: read the ID number on the image; a clearer copy lets the automatic duplicate check "
    "compare it with other accounts."
)


def identity_band(codes: set[str], id_shared: int, file_shared: int, rejected: int) -> tuple[str, list[str]]:
    """Duplicate-identity risk from counts only. Returns (band, reasons). NOT_CHECKED replaces LOW when the ID number
    could not be read, because then "no match" only covers the file."""
    id_hit = id_shared > 0 or "ID_IN_USE" in codes
    file_hit = file_shared > 0 or "DUPLICATE_DOCUMENT" in codes
    reasons = []
    if id_hit:
        reasons.append(f"ID number on {max(id_shared, 1)} other account(s)")
    if file_hit:
        reasons.append(f"same file on {max(file_shared, 1)} other account(s)")
    if rejected:
        reasons.append(f"{rejected} rejected submission(s) by this customer")
    if "SAME_AS_REJECTED" in codes:
        reasons.append("same file as a rejected submission")
    if (id_hit and file_hit) or ((id_hit or file_hit) and rejected):
        return "HIGH", reasons
    if id_hit or file_hit or rejected >= 2 or "SAME_AS_REJECTED" in codes:
        return "MEDIUM", reasons
    if any(c in codes for c in ID_UNREAD_CODES):
        return "NOT_CHECKED", [ID_NOT_CHECKED_REASON]
    return "LOW", reasons


def assess(summary: dict, signals: dict | None) -> dict:
    """`summary`: the stored check results (internal summary shape). `signals`: kyc-signals counts for the user, or
    None when unavailable. Pure function: same inputs, same result."""
    sid = summary["id"]
    findings = summary.get("findings") or []
    codes = {f.get("code") for f in findings}
    signals = signals or {}
    band, identity_reasons = identity_band(
        codes,
        int(signals.get("id_shared_with_accounts") or 0),
        int(signals.get("file_shared_with_accounts") or 0),
        int((summary.get("customer_history") or {}).get("rejected") or 0),
    )
    reasons = []
    for f in findings:
        code = f.get("code")
        if code not in RULES:
            continue  # NOTE and unknown codes carry no assessment
        category, reason, next_step, hard = RULES[code]
        reasons.append(
            {
                "code": code,
                "category": category,
                "severity": SEVERITY.get(f.get("severity"), "low"),
                "hard_failure": hard,
                "reason": reason,
                "evidence": [{"type": "finding", "ref": sid, "detail": code}],
                "next_step": next_step,
            }
        )
    missing = [MISSING_INFO[c] for c in MISSING_INFO if c in codes]
    if not summary.get("file_available", True):
        missing.append("document file deleted under the retention policy")

    base = {
        "submission_id": sid,
        "doc_type": summary.get("doc_type"),
        "verification_status": summary.get("verification_status"),
        "review_decision": summary.get("review_decision"),
        "identity": {
            "band": band,
            "reasons": identity_reasons,
            "signals_available": bool(signals),
            "id_compared": not any(c in codes for c in ID_UNREAD_CODES),
        },
        "reasons": reasons,
        "missing_information": missing,
        "categories": sorted({r["category"] for r in reasons}),
        "rules_version": RULES_VERSION,
        "advisory": True,
        "disclaimer": DISCLAIMER,
    }
    status_now = summary.get("verification_status")
    if status_now == "PENDING":
        return {**base, "status": "CHECKS_PENDING", "note": None, "recommended_actions": [PENDING_ACTION]}
    if "CHECK_FAILED" in codes or "NO_TEXT" in codes:
        actions = [MANUAL_ACTION] + [r["next_step"] for r in reasons] + _identity_actions(band) + [ADVISORY_ACTION]
        return {**base, "status": "MANUAL_CHECK", "note": None, "recommended_actions": _unique(actions)}

    hard = any(r["hard_failure"] for r in reasons)
    attention = any(r["severity"] in ("high", "medium") for r in reasons)
    if hard or band == "HIGH":
        note = "LIKELY_INVALID"
    elif attention or band == "MEDIUM" or missing:
        note = "NEEDS_ATTENTION"
    else:
        note = "LOOKS_CONSISTENT"
    actions = [HIGH_IDENTITY_ACTION if note == "LIKELY_INVALID" and not hard else NOTE_ACTIONS[note]]
    actions += [r["next_step"] for r in reasons if r["severity"] != "low"]
    actions += _identity_actions(band)
    actions.append(ADVISORY_ACTION)
    return {**base, "status": "ASSESSED", "note": note, "recommended_actions": _unique(actions)}


def _identity_actions(band: str) -> list[str]:
    if band in ("MEDIUM", "HIGH"):
        return ["Identity risk: check this customer's open claims with a fraud screen."]
    if band == "NOT_CHECKED":
        return [ID_NOT_CHECKED_ACTION]
    return []


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))
