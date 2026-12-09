"""Offline evaluation of the deterministic fraud scorer against the synthetic scenarios in
data-seed/agents/fraud_scenarios.json. Run directly for a report:

    .venv/Scripts/python.exe services/claims-service/tests/fraud_eval.py
"""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
SCENARIOS = Path(__file__).resolve().parents[3] / "data-seed" / "agents" / "fraud_scenarios.json"
TODAY = date(2026, 12, 9)
PROVIDER = "Sunrise Hospital"


def load() -> dict:
    return json.loads(SCENARIOS.read_text(encoding="utf-8"))


def build(spec: dict, defaults: dict) -> dict:
    """Turn one compact scenario into the scorer's inputs (claim, documents, others, prior, policy, kyc)."""
    s = {**defaults, **spec}
    start = TODAY - timedelta(days=s["policy_age_days"])
    incident = start + timedelta(days=s["incident_after_start"])
    filed = incident + timedelta(days=s["filed_after_incident"])
    sid = s["id"]
    documents = [
        {
            "id": i,
            "doc_type": d.get("doc_type", "invoice"),
            "sha256": f"{sid}-sha-{i}",
            "verification_status": "FLAGGED" if d.get("findings") else "CHECKS_PASSED",
            "review_decision": d.get("review_decision"),
            "extracted": {"invoice_number": d["invoice"], "amount": d["amount"], "provider": PROVIDER, "date": None},
            "findings": [{"code": c} for c in d.get("findings", [])],
        }
        for i, d in enumerate(s["documents"], start=1)
    ]
    others = []
    for n, o in enumerate(s.get("others", []), start=1):
        other = {"claim_number": f"CLM-OTHER-{sid}-{n}", "same_customer": o["same_customer"]}
        if "same_file_as" in o:
            other["sha256"] = documents[o["same_file_as"] - 1]["sha256"]
        if "invoice" in o:
            other.update(invoice_number=o["invoice"], provider=o.get("provider", PROVIDER), sha256=f"{sid}-other-{n}")
        others.append(other)
    prior = [
        {"claim_number": f"CLM-PRIOR-{sid}-{n}", "status": p["status"],
         "created_at": (filed - timedelta(days=p["days_ago"])).isoformat()}
        for n, p in enumerate(s.get("prior", []), start=1)
    ]  # fmt: skip
    kyc = s["kyc"]
    if kyc is not None:
        kyc = {
            "user_id": 900,
            "status": kyc["status"],
            "verified": kyc["status"] == "VERIFIED",
            "id_shared_with_accounts": kyc.get("id_shared", 0),
            "file_shared_with_accounts": kyc.get("file_shared", 0),
            "latest_finding_codes": [],
        }
    return {
        "claim": {
            "id": 1,
            "claim_number": f"CLM-EVAL-{sid}",
            "incident_date": incident.isoformat(),
            "amount_claimed": s["amount"],
            "created_at": filed.isoformat(),
        },
        "documents": documents,
        "others": others,
        "prior_claims": prior,
        "policy": {
            "policy_number": f"CW-EVAL-{sid}",
            "start_date": start.isoformat(),
            "end_date": None,
            "sum_insured": s["sum_insured"],
        },
        "kyc": kyc,
    }


def evaluate() -> dict:
    for path in (SERVICE, SERVICE.parent / "common"):  # also works when run directly, outside pytest
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    from app import fraud

    data = load()
    rows = []
    for spec in data["scenarios"]:
        inputs = build(spec, data["defaults"])
        result = fraud.assess(**inputs, today=TODAY)
        raised = [s["code"] for s in result["signals"]]
        rows.append(
            {
                "id": spec["id"],
                "label": spec["label"],
                "band": result["band"],
                "score": result["score"],
                "signals": raised,
                "missing": sorted(set(spec.get("expect", [])) - set(raised)),
                "explained": all(s["reason"] and s["evidence"] and s["next_step"] for s in result["signals"]),
                "result": result,
            }
        )
    high = [r for r in rows if r["label"] == "HIGH"]
    medium = [r for r in rows if r["label"] == "MEDIUM"]
    normal = [r for r in rows if r["label"] == "NORMAL"]
    expected = sum(len(s.get("expect", [])) for s in data["scenarios"])
    return {
        "rows": rows,
        "high_recall": sum(r["band"] == "HIGH" for r in high) / len(high),
        "medium_or_above_recall": sum(r["band"] in ("HIGH", "MEDIUM") for r in high + medium) / len(high + medium),
        "medium_exact": sum(r["band"] == "MEDIUM" for r in medium) / len(medium),
        "normal_flagged_rate": sum(r["band"] != "LOW" for r in normal) / len(normal),
        "signal_recall": 1 - sum(len(r["missing"]) for r in rows) / expected,
        "all_explained": all(r["explained"] for r in rows),
        "counts": {"HIGH": len(high), "MEDIUM": len(medium), "NORMAL": len(normal)},
    }


def report(m: dict) -> str:
    lines = [f"{'id':4} {'label':7} {'band':7} {'score':>5}  signals"]
    for r in m["rows"]:
        agrees = (r["label"] == "NORMAL") == (r["band"] == "LOW") and (r["label"] != "HIGH" or r["band"] == "HIGH")
        signals = ", ".join(r["signals"]) or "-"
        flag = "" if agrees else "  <-- differs"
        lines.append(f"{r['id']:4} {r['label']:7} {r['band']:7} {r['score']:>5}  {signals}{flag}")
    lines += [
        "",
        f"scenarios: {m['counts']}",
        f"HIGH recall (labelled HIGH scored HIGH):     {m['high_recall']:.2f}  (target >= 0.90)",
        f"HIGH+MEDIUM scored MEDIUM or above:          {m['medium_or_above_recall']:.2f}",
        f"MEDIUM labelled scored exactly MEDIUM:       {m['medium_exact']:.2f}",
        f"NORMAL scored MEDIUM or above (false flags): {m['normal_flagged_rate']:.2f}  (target <= 0.10)",
        f"expected signals raised:                     {m['signal_recall']:.2f}",
        f"every signal has reason, evidence, next step: {m['all_explained']}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(report(evaluate()))
