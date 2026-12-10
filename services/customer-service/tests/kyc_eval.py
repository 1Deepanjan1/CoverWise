"""Offline evaluation of the P2 KYC assessment on synthetic cases (data-seed/agents/kyc_cases.json).

Each case's OCR text runs through the real automatic checks (kyc_checks.check_document), then the deterministic
assessment (kyc_assessment.assess). Run directly for a report:

    .venv/Scripts/python.exe services/customer-service/tests/kyc_eval.py
"""

import json
import sys
from datetime import date
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
CASES = Path(__file__).resolve().parents[3] / "data-seed" / "agents" / "kyc_cases.json"
TODAY = date(2026, 12, 10)


def _paths() -> None:
    for path in (SERVICE, SERVICE.parent / "common"):  # also works when run directly, outside pytest
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


def evaluate() -> dict:
    _paths()
    from app import kyc_assessment, kyc_checks

    aadhaar_base = "99990000412"
    aadhaar = aadhaar_base + kyc_checks.verhoeff_check_digit(aadhaar_base)
    values = {
        "{PAN}": "ZZQPV4821K",
        "{PAN_COMPANY}": "ZZQCV4821K",
        "{AADHAAR}": f"{aadhaar[:4]} {aadhaar[4:8]} {aadhaar[8:]}",
        "{AADHAAR_BAD}": f"{aadhaar[:4]} {aadhaar[4:8]} {aadhaar[8:11]}{(int(aadhaar[-1]) + 1) % 10}",
        "{PASSPORT}": "W9876543",
        "{LICENCE}": "XX99 2015 0001234",
    }
    data = json.loads(CASES.read_text(encoding="utf-8"))
    rows = []
    for i, case in enumerate(data["cases"], start=1):
        text = "\n".join(line for line in case["lines"])
        for key, value in values.items():
            text = text.replace(key, value)
        p = case.get("profile", data["profile"])
        profile = kyc_checks.Profile(
            full_name=p["full_name"],
            date_of_birth=date.fromisoformat(p["date_of_birth"]) if p["date_of_birth"] else None,
        )
        sha = f"sha-{case['id']}"
        _, _, _, digest = kyc_checks.check_document(text, case["doc_type"], profile, sha, [], today=TODAY)
        others = [
            kyc_checks.OtherSubmission(
                same_user=o["same_user"],
                sha256=sha if o.get("same_file") else f"other-{case['id']}",
                id_hash=digest if o.get("same_id") else None,
                rejected=False,
            )
            for o in case.get("others", [])
        ]
        status, _, findings, _ = kyc_checks.check_document(text, case["doc_type"], profile, sha, others, today=TODAY)
        rejected = int(case.get("rejected_before") or 0)
        summary = {
            "id": i,
            "doc_type": case["doc_type"],
            "verification_status": status,
            "review_decision": None,
            "file_available": True,
            "findings": [{"code": f["code"], "severity": f["severity"]} for f in findings],
            "customer_history": {"submissions": 1 + rejected, "rejected": rejected},
        }
        foreign = [o for o in case.get("others", []) if not o["same_user"]]
        signals = {
            "id_shared_with_accounts": sum(1 for o in foreign if o.get("same_id")),
            "file_shared_with_accounts": sum(1 for o in foreign if o.get("same_file")),
        }
        result = kyc_assessment.assess(summary, signals)
        expect = case["expect"]
        codes = [r["code"] for r in result["reasons"]]
        rows.append(
            {
                "id": case["id"],
                "description": case["description"],
                "expected": (expect.get("note"), expect["band"]),
                "got": (result["note"], result["identity"]["band"]),
                "status": result["status"],
                "codes": codes,
                "missing_codes": sorted(set(expect.get("codes", [])) - set(codes)),
                "status_ok": result["status"] == expect.get("status", "ASSESSED"),
                "explained": all(r["reason"] and r["evidence"] and r["next_step"] for r in result["reasons"]),
                "result": result,
            }
        )
    agree = [r for r in rows if r["expected"] == r["got"] and r["status_ok"]]
    return {
        "rows": rows,
        "agreement": len(agree) / len(rows),
        "note_agreement": sum(r["expected"][0] == r["got"][0] for r in rows) / len(rows),
        "band_agreement": sum(r["expected"][1] == r["got"][1] for r in rows) / len(rows),
        "codes_raised": all(not r["missing_codes"] for r in rows),
        "all_explained": all(r["explained"] for r in rows),
        "count": len(rows),
    }


def report(m: dict) -> str:
    lines = [f"{'id':4} {'expected':26} {'got':26} codes"]
    for r in m["rows"]:
        exp, got = f"{r['expected'][0]}/{r['expected'][1]}", f"{r['got'][0]}/{r['got'][1]}"
        flag = "" if r["expected"] == r["got"] and r["status_ok"] else "  <-- differs"
        lines.append(f"{r['id']:4} {exp:26} {got:26} {', '.join(r['codes']) or '-'}{flag}")
    lines += [
        "",
        f"cases: {m['count']}",
        f"note and band agree with the expected review: {m['agreement']:.2f}",
        f"note agreement: {m['note_agreement']:.2f}   identity band agreement: {m['band_agreement']:.2f}",
        f"expected finding codes raised: {m['codes_raised']}   every reason cited and explained: {m['all_explained']}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(report(evaluate()))
