"""Synthetic evaluation of the P3 claim assessment (rules stage).

Each case in data-seed/agents/claim_cases.json is turned into fictional OCR text per document, run through the real
claim document checks (verification.check_document) and then the deterministic assessment (claim_assessment.assess).
The agent stage (citations from the policy wording and the quality gate) is evaluated in
services/agent-service/tests/claim_eval_agent.py with the same cases.

    .venv\\Scripts\\python.exe services\\claims-service\\tests\\claim_eval.py

`build(verification, claim_assessment)` takes the two modules as arguments so the agent-service evaluation can load
them by file path; this file imports only the standard library at the top.
"""

import hashlib
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "data-seed" / "agents" / "claim_cases.json"
TODAY = date(2026, 12, 10)
PROVIDER = "Sunrise Multispeciality Hospital (fictional)"


def _d(value: str) -> str:
    return date.fromisoformat(value).strftime("%d/%m/%Y")


def document_lines(spec: dict, insured: str, case_id: str) -> list[str]:
    """Fictional OCR text for one document of a case."""
    name = spec.get("name", insured)
    kind = spec["type"]
    if spec.get("unreadable"):
        return ["SPECIMEN"]
    if kind in ("invoice", "hospital_bill"):
        return [
            PROVIDER,
            "12 Lake View Road, Pune (fictional address)",
            "TAX INVOICE",
            f"Invoice No: EV-{case_id}-{kind[:4].upper()}",
            f"Invoice Date: {_d(spec['date'])}",
            f"Patient Name: {name}",
            "Room charges and treatment",
            f"Grand Total: Rs. {spec['amount']}",
        ]
    if kind == "discharge_summary":
        return [
            PROVIDER,
            "DISCHARGE SUMMARY",
            f"Patient Name: {name}",
            f"Discharge Date: {_d(spec['date'])}",
            "Condition at discharge: stable",
        ]
    if kind == "repair_estimate":
        return [
            "Speedline Motors Workshop (fictional)",
            "REPAIR ESTIMATE",
            f"Customer Name: {name}",
            f"Estimate Date: {_d(spec['date'])}",
            "Bumper replacement and paint",
            f"Grand Total: Rs. {spec['amount']}",
        ]
    if kind == "police_report":
        return ["POLICE REPORT - FICTIONAL SPECIMEN", f"Report Date: {_d(spec['date'])}", "Complaint registered."]
    return [
        "CERTIFICATE (SPECIMEN, FICTIONAL)",
        f"Name: {name}",
        f"Date: {_d(spec['date'])}",
        "Issued by the registrar.",
    ]


def build(verification, claim_assessment) -> list[tuple[dict, dict]]:
    """[(case, assessment)] for every case, through the real document checks and the real assessment."""
    data = json.loads(CASES.read_text(encoding="utf-8"))
    insured, out = data["insured"], []
    for case in data["cases"]:
        plan = data["plans"][case["plan"]]
        start = case.get("policy_start", "2026-06-01")
        end = case.get("policy_end", "2027-05-31")
        si = float(case.get("sum_insured", 500000))
        policy = {
            "policy_number": f"CW-EVAL-{case['id']}",
            "status": case.get("policy_status", "ACTIVE"),
            "start_date": start,
            "end_date": end,
            "sum_insured": si,
            "plan_id": plan["id"],
        }
        ctx = verification.ClaimContext(
            insured_name=insured,
            nominee_name="Ravi Verma" if case["claim_type"] == "death" else None,
            incident_date=date.fromisoformat(case["incident"]),
            amount_claimed=float(case["amount"]),
            sum_insured=si,
            policy_start=date.fromisoformat(start),
            policy_end=date.fromisoformat(end),
            claim_type=case["claim_type"],
            today=TODAY,
        )
        documents = []
        for i, spec in enumerate(case["documents"], start=1):
            if spec.get("pending"):
                documents.append(
                    {
                        "id": i,
                        "doc_type": spec["type"],
                        "verification_status": "PENDING",
                        "review_decision": None,
                        "extracted": {},
                        "findings": [],
                    }
                )
                continue
            text = "\n".join(document_lines(spec, insured, case["id"]))
            sha = hashlib.sha256(text.encode()).hexdigest()
            status, fields, findings = verification.check_document(text, spec["type"], ctx, sha, [])
            documents.append(
                {
                    "id": i,
                    "doc_type": spec["type"],
                    "verification_status": status,
                    "review_decision": "REJECTED" if spec.get("rejected") else None,
                    "extracted": {k: fields.get(k) for k in ("invoice_number", "date", "amount", "provider")},
                    "findings": [{"code": f["code"], "severity": f["severity"]} for f in findings],
                }
            )
        summary = {
            **verification.claim_summary(float(case["amount"]), documents),
            "bill_documents": sum(
                1
                for d in documents
                if d["doc_type"] in claim_assessment.BILL_TYPES and d["verification_status"] != "PENDING"
            ),
        }
        facts = {
            "id": i,
            "claim_number": f"CLM-EVAL-{case['id']}",
            "policy_id": 1,
            "category": plan["category"],
            "claim_type": case["claim_type"],
            "status": "SUBMITTED",
            "incident_date": case["incident"],
            "created_at": case["created"],
            "amount_claimed": float(case["amount"]),
            "description": case["text"],
        }
        terms = {k: plan[k] for k in ("id", "exclusions", "features")}
        out.append((case, claim_assessment.assess(facts, documents, summary, policy, terms, today=TODAY)))
    return out


def evaluate(pairs: list[tuple[dict, dict]]) -> dict:
    rows = []
    for case, result in pairs:
        exp = case["expect"]
        codes = {r["code"] for r in result["reasons"]}
        rng = result["payable_range"]
        rows.append(
            {
                "id": case["id"],
                "description": case["description"],
                "expected": exp.get("rules"),
                "got": result["suggestion"],
                "status_ok": result["status"] == exp.get("status", "ASSESSED"),
                "codes": sorted(codes),
                "codes_ok": set(exp.get("codes", [])) <= codes,
                "range_ok": all(rng[k] == exp[k] for k in ("low", "high") if k in exp),
                "missing_ok": exp.get("missing", result["missing_evidence"]) == result["missing_evidence"],
                "explained": all(r["evidence"] and r["next_step"] and r["reason"] for r in result["reasons"]),
                "range_bounded": rng["low"] <= rng["high"] <= float(result["amount_claimed"]),
            }
        )
    n = len(rows)
    return {
        "count": n,
        "rows": rows,
        "agreement": sum(r["expected"] == r["got"] and r["status_ok"] for r in rows) / n,
        "codes_raised": all(r["codes_ok"] for r in rows),
        "ranges_ok": all(r["range_ok"] and r["range_bounded"] for r in rows),
        "missing_ok": all(r["missing_ok"] for r in rows),
        "explained": all(r["explained"] for r in rows),
    }


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(ROOT / "services" / "common"))
    from app import claim_assessment, verification

    m = evaluate(build(verification, claim_assessment))
    print(f"{'id':<4} {'expected':<20} {'got':<20} codes")
    for r in m["rows"]:
        flag = "" if r["expected"] == r["got"] and r["codes_ok"] and r["range_ok"] else "  <-- differs"
        print(f"{r['id']:<4} {str(r['expected']):<20} {str(r['got']):<20} {', '.join(r['codes']) or '-'}{flag}")
    print(f"\ncases: {m['count']}   suggestion agreement: {m['agreement']:.2f}")
    print(f"expected codes raised: {m['codes_raised']}   payable ranges as expected and bounded: {m['ranges_ok']}")
    print(f"missing evidence as expected: {m['missing_ok']}   every reason cited and explained: {m['explained']}")


if __name__ == "__main__":
    main()
