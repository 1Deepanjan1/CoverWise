"""Synthetic evaluation of the P3 Claim Assessment Agent (agent stage), the same cases as the rules stage.

For every case in data-seed/agents/claim_cases.json:
  1. claims-service's real document checks and claim assessment (loaded by file path; pure modules);
  2. the policy wording: the case plan's sections from data-seed/agents/claim_wording.json (generated from the published
     policy wordings). A small keyword retriever returns the top 3 sections per topic query; sections of the topics a
     case lists under "missing_wording" are left out, to simulate a retrieval miss (live RAG: see the live tests);
  3. the agent's own code: claim.assess (citations) and claim.quality_gate with the case's fraud band.

    .venv\\Scripts\\python.exe services\\agent-service\\tests\\claim_eval_agent.py
"""

import importlib
import importlib.util
import json
import re
import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[2]
ROOT = SERVICES.parent
WORDING = json.loads((ROOT / "data-seed" / "agents" / "claim_wording.json").read_text(encoding="utf-8"))
SECTION_WORDS = {
    "cover": ("covered", "benefit", "sum assured", "about this policy"),
    "exclusions": ("exclusion",),
    "waiting_periods": ("waiting period",),
    "limits": ("co-payment", "limit", "deductible"),
    "claims": ("claim",),
}


def _load_claims_modules():
    """claims-service's pure verification and claim_assessment modules, as package `claims_app` (no name clash with
    agent-service's `app`), plus its evaluation case builder."""
    app_dir = SERVICES / "claims-service" / "app"
    if "claims_app" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "claims_app", app_dir / "__init__.py", submodule_search_locations=[str(app_dir)]
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules["claims_app"] = module
        spec.loader.exec_module(module)
    verification = importlib.import_module("claims_app.verification")
    assessment = importlib.import_module("claims_app.claim_assessment")
    spec = importlib.util.spec_from_file_location(
        "claims_eval", SERVICES / "claims-service" / "tests" / "claim_eval.py"
    )
    claims_eval = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(claims_eval)
    return verification, assessment, claims_eval


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


def search(plan_slug: str, query: str, hidden: list[str]) -> list[dict]:
    """Top 3 sections of the plan's wording by keyword overlap (heading words count three times)."""
    doc = WORDING["plans"][plan_slug]
    words = _tokens(query)
    scored = []
    for s in doc["sections"]:
        heading = s["section"].lower()
        if any(w in heading for t in hidden for w in SECTION_WORDS[t]):
            continue  # simulated retrieval miss for this topic
        score = 3 * len(words & _tokens(s["section"])) + len(words & _tokens(s["content"]))
        if score:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    return [{**s, "title": doc["title"], "document_id": 1} for _, s in scored[:3]]


def run_case(case: dict, result: dict, claim_module) -> dict:
    """The agent's claim assessment for one case: citations, then the quality gate after the fraud screen."""
    plan = case["plan"]
    evidence = {"claim_assessment:1": {"source": "claim_assessment", "data": result}}
    for topic in result.get("wording_topics") or []:
        hits = search(plan, topic["query"], case["agent"].get("missing_wording", []))
        evidence[f"policy_wording_search:1:{topic['topic']}"] = {"source": "policy_wording_search", "data": hits}
    assessed = claim_module.assess({"evidence": evidence})
    fraud = {"status": "SCORED", "band": case["agent"]["fraud_band"]}
    return claim_module.quality_gate(assessed, fraud)


def evaluate(claim_module) -> dict:
    verification, assessment, claims_eval = _load_claims_modules()
    rows = []
    for case, result in claims_eval.build(verification, assessment):
        out = run_case(case, result, claim_module)
        exp = case["expect"]
        sections = {s["section"]: s["content"] for s in WORDING["plans"][case["plan"]]["sections"]}
        valid = [
            any(w in c["section"].lower() for w in SECTION_WORDS[c["topic"]]) and c["quote"] in sections[c["section"]]
            for c in out.get("citations") or []
        ]
        hidden = set(case["agent"].get("missing_wording", []))
        needs = [r for r in out.get("reasons") or [] if r.get("wording_topic") and r["wording_topic"] not in hidden]
        rows.append(
            {
                "id": case["id"],
                "expected": exp.get("final"),
                "got": out.get("suggestion"),
                "rules": out.get("rules_suggestion"),
                "gate": [g["rule"] for g in out.get("quality_gate") or []],
                "gate_ok": exp.get("gate", [g["rule"] for g in out.get("quality_gate") or []])
                == [g["rule"] for g in out.get("quality_gate") or []],
                "citations": len(valid),
                "valid_citations": sum(valid),
                "reasons_needing_wording": len(needs),
                "reasons_cited": sum(1 for r in needs if r["citations"]),
                "cover_cited": (out.get("coverage") or {}).get("cover_cited"),
                "raised": out.get("suggestion") != out.get("rules_suggestion")
                and out.get("suggestion") != "NEEDS_INFORMATION",
            }
        )
    n = len(rows)
    total_citations = sum(r["citations"] for r in rows)
    needing = sum(r["reasons_needing_wording"] for r in rows)
    return {
        "count": n,
        "rows": rows,
        "agreement": sum(r["expected"] == r["got"] for r in rows) / n,
        "gate_ok": all(r["gate_ok"] for r in rows),
        "citation_validity": sum(r["valid_citations"] for r in rows) / total_citations if total_citations else 0.0,
        "citations": total_citations,
        "reason_citation_coverage": sum(r["reasons_cited"] for r in rows) / needing if needing else 1.0,
        "never_raised": not any(r["raised"] for r in rows),
    }


def main() -> None:
    sys.path.insert(0, str(SERVICES / "agent-service"))
    sys.path.insert(0, str(SERVICES / "common"))
    from app import claim

    m = evaluate(claim)
    print(f"{'id':<4} {'rules':<20} {'final (agent)':<20} {'expected':<20} gate / citations")
    for r in m["rows"]:
        flag = "" if r["expected"] == r["got"] and r["gate_ok"] else "  <-- differs"
        print(
            f"{r['id']:<4} {str(r['rules']):<20} {str(r['got']):<20} {str(r['expected']):<20} "
            f"{','.join(r['gate']) or '-'} / {r['valid_citations']}/{r['citations']}{flag}"
        )
    print(
        f"\ncases: {m['count']}   final suggestion agreement: {m['agreement']:.2f}   "
        f"quality gate as expected: {m['gate_ok']}"
    )
    print(
        f"citations: {m['citations']}   valid: {m['citation_validity']:.2f}   "
        f"reasons needing wording that are cited: {m['reason_citation_coverage']:.2f}   "
        f"never raised: {m['never_raised']}"
    )


if __name__ == "__main__":
    main()
