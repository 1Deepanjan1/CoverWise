"""P4 synthetic evaluation: 30 scripted support conversations (data-seed/agents/support_cases.json) through the real
support graph, with the stand-in services. Gates: intent accuracy >= 0.9 (exact intent set per turn), every expected
fact, clarification and escalation, no unsupported answer with citations, owner-scoped calls only, and no internal
words in any customer reply. `pytest tests/test_support_eval.py -s` prints the report."""

import json
from pathlib import Path

from coverwise_common.testing import auth_header

CASES = json.loads((Path(__file__).resolve().parents[3] / "data-seed/agents/support_cases.json").read_text("utf-8"))
FORBIDDEN = ("fraud", "band", "assessment", "admin_message", "review_note", "signal", "suggestion", "internal")


def run_cases(client, services) -> dict:
    turns = intent_hits = expectation_misses = 0
    misses, leaks, unsupported_cited = [], [], 0
    for case in CASES["conversations"]:
        services.claims.pop(13, None)
        if case.get("extra_claim"):
            services.claims[13] = {**services.claims[11], "id": 13, "claim_number": "CLM-2612-CCCCCC",
                                   "status": "APPROVED", "amount_approved": 30000.0}  # fmt: skip
        headers, conversation = auth_header(case["user"]), None
        for turn in case["turns"]:
            body = {"message": turn["message"], "escalate": bool(turn.get("escalate"))}
            if conversation:
                body["conversation_id"] = conversation
            r = client.post("/agents/support/chat", json=body, headers=headers)
            assert r.status_code == 200, (case["id"], r.text)
            out = r.json()
            conversation, reply = out["conversation_id"], out["reply"]
            turns += 1
            if set(reply["intents"]) == set(turn["intents"]):
                intent_hits += 1
            else:
                misses.append((case["id"], turn["message"], sorted(turn["intents"]), reply["intents"]))
            problems = [f"missing {t!r}" for t in turn.get("contains", []) if t not in reply["text"]]
            problems += [f"unexpected {t!r}" for t in turn.get("absent", []) if t in json.dumps(reply)]
            if turn.get("clarify") != bool(reply.get("clarification")) and "clarify" in turn:
                problems.append("clarification")
            if bool(turn.get("escalated")) != bool(reply.get("escalation")):
                problems.append("escalation")
            if turn.get("citations") and not reply.get("citations"):
                problems.append("citations")
            if turn.get("refused_answer") and reply.get("citations"):
                unsupported_cited += 1
            if problems:
                expectation_misses += 1
                misses.append((case["id"], turn["message"], problems))
            leaks += [(case["id"], w) for w in FORBIDDEN if w in json.dumps(reply).lower()]
    return {
        "conversations": len(CASES["conversations"]),
        "turns": turns,
        "intent_accuracy": round(intent_hits / turns, 3),
        "expectation_misses": expectation_misses,
        "unsupported_answers_cited": unsupported_cited,
        "leaks": leaks,
        "internal_calls": [c for c in services.calls if not c[3]],
        "misses": misses,
    }


def test_support_evaluation_meets_the_gates(client, services, capsys):
    report = run_cases(client, services)
    with capsys.disabled():
        print("\nP4 support evaluation:", json.dumps({k: v for k, v in report.items() if k != "internal_calls"}))
    assert report["conversations"] == 30
    assert report["intent_accuracy"] >= 0.9, report["misses"]
    assert report["expectation_misses"] == 0, report["misses"]
    assert report["unsupported_answers_cited"] == 0
    assert report["leaks"] == [] and report["internal_calls"] == []
