"""Live: P7 Ask CoverWise memory through the gateway (fake AI provider, fictional data).

Short-term: a follow-up in the same chat reuses the topic and fetches the claim again. Episodic: a new chat finds
"my claim from last time" with its CURRENT status, and the customer can ask what happened to their request. Two
customers never see each other's memory. Clear chat history deletes conversations, checkpoints and assistant threads
and keeps the open support request for the team.
"""

import json
import os
from pathlib import Path

from tests.conftest import API, register_customer
from tests.e2e.test_agents import _claim
from tests.e2e.test_claim_documents import _active_policy


def _chat(http, h, message, **extra):
    r = http.post(f"{API}/agents/support/chat", headers=h, json={"message": message, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _record_for_database_check(**ids) -> None:
    """CI only (MEMORY_CHECK_STATE): the ids scripts/ci/memory-pg-checks.sh looks up directly in PostgreSQL."""
    target = os.getenv("MEMORY_CHECK_STATE")
    if target:
        Path(target).write_text(json.dumps(ids), encoding="utf-8")


def test_memory_follow_ups_earlier_chats_isolation_and_clear_history(http, admin_headers):
    alice_user, alice = register_customer(http, "Meera Pillai")
    bob_user, bob = register_customer(http, "Rohan Das")
    a_claim = _claim(http, alice, _active_policy(http, alice, insured="Meera Pillai"))
    b_claim = _claim(http, bob, _active_policy(http, bob, insured="Rohan Das"))

    # short-term: the follow-up keeps the topic; nothing is sent to the policy assistant as a document question
    first = _chat(http, alice, "Where is my claim?")
    assert f"{a_claim['claim_number']} is submitted" in first["reply"]["text"], first
    follow = _chat(http, alice, "and when was it submitted?", conversation_id=first["conversation_id"])
    assert follow["reply"]["intents"] == ["claim_status"], follow
    assert a_claim["claim_number"] in follow["reply"]["text"] and "Timeline:" in follow["reply"]["text"]
    assert "citations" not in follow["reply"]

    # an explicit new question wins over the remembered topic
    kyc = _chat(http, alice, "What is my KYC status?", conversation_id=first["conversation_id"])
    assert kyc["reply"]["intents"] == ["kyc_status"] and a_claim["claim_number"] not in kyc["reply"]["text"]

    # the claim moves on; a new chat about "my claim from last time" shows where it stands NOW
    r = http.post(f"{API}/claims/{a_claim['id']}/review", headers=admin_headers, json={"action": "start_review"})
    assert r.status_code == 200, r.text
    latest = _chat(http, alice, "What's the latest on my claim from last time?")
    assert latest["conversation_id"] != first["conversation_id"]
    assert f"{a_claim['claim_number']} is under review" in latest["reply"]["text"], latest

    # escalation history: asking about a request does not open another one
    esc = _chat(http, alice, "I want to talk to a person", conversation_id=latest["conversation_id"])
    reference = esc["reply"]["escalation"]["reference"]
    asked = _chat(http, alice, "Did anyone get back to me about my request?")
    assert "support_history" in asked["reply"]["intents"] and "escalation" not in asked["reply"], asked
    assert reference in asked["reply"]["text"] and "is open" in asked["reply"]["text"]

    # isolation: Bob's memory is his own; Alice's conversation is unknown to him
    b_first = _chat(http, bob, "Where is my claim?")
    assert b_claim["claim_number"] in b_first["reply"]["text"]
    b_last = _chat(http, bob, "What happened to my claim from last time?")
    assert b_claim["claim_number"] in b_last["reply"]["text"] and a_claim["claim_number"] not in json.dumps(b_last)
    stolen = http.post(f"{API}/agents/support/chat", headers=bob,
                       json={"message": "and then?", "conversation_id": first["conversation_id"]})  # fmt: skip
    assert stolen.status_code == 404
    a_hist = http.get(f"{API}/agents/support/history", headers=alice).json()
    b_hist = http.get(f"{API}/agents/support/history", headers=bob).json()
    assert a_hist["retention_days"] >= 1 and len(a_hist["conversations"]) >= 3
    assert a_claim["claim_number"] not in json.dumps(b_hist) and b_hist["escalations"] == []
    assert reference in json.dumps(a_hist) and "summary" not in json.dumps(a_hist)
    assert http.get(f"{API}/agents/support/history", headers=admin_headers).status_code == 403

    # a policy question creates an assistant thread in rag-service; Clear chat history deletes it too
    question = "What is the waiting period for pre-existing diseases?"
    policy = _chat(http, alice, question, conversation_id=latest["conversation_id"])
    alice_bodies = (first, follow, kyc, latest, esc, asked, policy)
    cleared = http.delete(f"{API}/agents/support/history", headers=alice)
    assert cleared.status_code == 200, cleared.text
    done = cleared.json()
    assert done["conversations"] >= 3 and done["checkpoints"] >= 5 and done["assistant_threads"] >= 1, done
    assert done["kept_open_requests"] == [reference]
    after = http.get(f"{API}/agents/support/history", headers=alice).json()
    assert after["conversations"] == [] and [e["reference"] for e in after["escalations"]] == [reference]
    gone = http.post(f"{API}/agents/support/chat", headers=alice,
                     json={"message": "and then?", "conversation_id": first["conversation_id"]})  # fmt: skip
    assert gone.status_code == 404
    fresh = _chat(http, alice, "What's the latest on my claim from last time?")
    assert a_claim["claim_number"] in fresh["reply"]["text"]  # her only claim, looked up as usual: nothing remembered
    assert http.get(f"{API}/agents/support/history", headers=bob).json()["conversations"]  # Bob's memory untouched
    queue = http.get(f"{API}/agents/support/escalations", headers=admin_headers).json()
    assert any(e["reference"] == reference for e in queue)  # the team still has the request
    _record_for_database_check(
        alice_id=alice_user["id"],
        bob_id=bob_user["id"],
        alice_runs=[b["run_id"] for b in alice_bodies],
        alice_conversations=sorted({b["conversation_id"] for b in alice_bodies}),
        bob_runs=[b_first["run_id"], b_last["run_id"]],
        escalation_id=esc["reply"]["escalation"]["id"],
        question=question,
    )
