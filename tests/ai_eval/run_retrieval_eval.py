"""Retrieval evaluation on the golden question set (stack running, knowledge seeded).

Metrics: hit@1, recall@k (expected document in the top k), MRR, fact coverage (must_include found in the
top 3 chunks), and access-control leaks (admin-only documents retrieved for a customer).
Exit code 1 if recall@k < 0.90 or any leak is found.

Usage: .venv\\Scripts\\python.exe tests\\ai_eval\\run_retrieval_eval.py [--k 6]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
RAG = os.getenv("RAG_SERVICE_URL", "http://127.0.0.1:8010")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=6)
    args = parser.parse_args()
    golden = [
        json.loads(line)
        for line in (ROOT / "tests" / "ai_eval" / "golden_questions.jsonl").read_text().splitlines()
        if line
    ]
    headers = {"X-Internal-Token": os.environ["INTERNAL_SERVICE_TOKEN"]}
    rows, hits1, recall, rr, facts_ok, facts_total, leaks = [], 0, 0, 0.0, 0, 0, []
    scored = [g for g in golden if g.get("expected_title")]
    with httpx.Client(timeout=60) as http:
        for g in golden:
            res = http.post(
                f"{RAG}/internal/search",
                headers=headers,
                json={"query": g["question"], "role": g["role"], "top_n": args.k},
            ).json()
            titles = [r["title"] for r in res]
            if g.get("must_not_retrieve") and g["must_not_retrieve"] in titles:
                leaks.append(g["id"])
            if not g.get("expected_title"):
                continue
            rank = titles.index(g["expected_title"]) + 1 if g["expected_title"] in titles else None
            hits1 += rank == 1
            recall += rank is not None
            rr += 1 / rank if rank else 0
            if g["must_include"]:
                facts_total += 1
                top = " ".join(r["content"] for r in res[:3])
                facts_ok += all(m in top for m in g["must_include"])
            rows.append({"id": g["id"], "rank": rank, "top": titles[:3]})
    n = len(scored)
    summary = {
        "questions": n,
        "k": args.k,
        "hit@1": round(hits1 / n, 3),
        f"recall@{args.k}": round(recall / n, 3),
        "mrr": round(rr / n, 3),
        "fact_coverage@3": round(facts_ok / facts_total, 3) if facts_total else None,
        "access_leaks": leaks,
        "misses": [r for r in rows if r["rank"] is None],
    }
    out = ROOT / "logs" / "ai-eval-retrieval.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "misses"}, indent=2))
    for miss in summary["misses"]:
        print(f"MISS {miss['id']}: top={miss['top']}")
    return 0 if summary[f"recall@{args.k}"] >= 0.90 and not leaks else 1


if __name__ == "__main__":
    sys.exit(main())
