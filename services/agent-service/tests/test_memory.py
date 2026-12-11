"""P7 Ask CoverWise memory: short-term follow-ups, episodic history across chats, isolation between customers,
retention, Clear chat history (conversations, checkpoints, assistant threads) and the migration of existing tables."""

import json
from datetime import UTC, datetime, timedelta

from conftest import restart_graph
from sqlalchemy import create_engine, inspect, select, text

from app import memory
from app.checkpoint import get_checkpointer
from app.database import database
from app.models import AgentRun, AgentStep, SupportConversation, SupportEscalation
from coverwise_common.db import Database
from coverwise_common.testing import auth_header

ALICE = auth_header(5)  # claim 11 CLM-2612-AAAAAA, policy 21, payment 41
BOB = auth_header(6)  # claim 12 CLM-2612-BBBBBB, policy 22, payment 42
ADMIN = auth_header(1, "admin")


def chat(client, message, headers=ALICE, **extra):
    r = client.post("/agents/support/chat", json={"message": message, **extra}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def second_claim(services, number="CLM-2612-CCCCCC", status="UNDER_REVIEW"):
    services.claims[13] = {**services.claims[11], "id": 13, "claim_number": number, "status": status}


def memory_note(body):
    from app import runner

    return (runner.state_values(body["run_id"]).get("support") or {}).get("memory")


def owner_tools(services, start=0):
    return [c[2] for c in services.calls[start:] if c[3]]


# ---------------------------------------------------------------- short-term memory
def test_follow_up_reuses_the_topic_and_fetches_the_current_status(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    assert "is submitted" in first["reply"]["text"]
    services.claims[11]["status"] = "UNDER_REVIEW"  # it moved on since the last turn
    follow = chat(client, "and when was it submitted?", conversation_id=first["conversation_id"])
    reply = follow["reply"]
    assert reply["intents"] == ["claim_status"]
    assert "CLM-2612-AAAAAA is under review" in reply["text"]  # fetched again: never the remembered "submitted"
    assert "Timeline: submitted 2026-12-01" in reply["text"]
    assert memory_note(follow) == {"used": "topic", "intents": ["claim_status"]}
    assert "citations" not in reply  # not sent to the policy assistant as a document question


def test_memory_stores_identifiers_only_never_statuses_or_records(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    with database.SessionLocal() as db:
        conv = db.get(SupportConversation, first["conversation_id"])
        stored = json.dumps({"topic": conv.topic, "refs": conv.refs, "topics": conv.topics})
    assert conv.topic == [{"intent": "claim_status", "refs": ["CLM-2612-AAAAAA"]}]
    assert conv.refs == {"claim_status": ["CLM-2612-AAAAAA"]} and conv.outcome == "answered"
    for leaked in ("SUBMITTED", "submitted", "amount", "11800", "events", "Hospitalisation"):
        assert leaked not in stored


def test_an_explicit_new_question_wins_over_the_remembered_topic(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    cid = first["conversation_id"]
    kyc = chat(client, "What is my KYC status?", conversation_id=cid)["reply"]
    assert kyc["intents"] == ["kyc_status"] and "CLM-" not in kyc["text"]
    # and the topic is now KYC, so the next follow-up is about KYC
    follow = chat(client, "and what about it now?", conversation_id=cid)
    assert follow["reply"]["intents"] == ["kyc_status"]


def test_a_named_number_beats_memory_and_another_customers_number_is_not_found(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    probe = chat(client, "what about CLM-2612-BBBBBB?", conversation_id=first["conversation_id"])
    assert "couldn't find that claim number" in probe["reply"]["text"]
    assert "BBBBBB is" not in probe["reply"]["text"]


def test_ambiguous_reference_asks_which_record_instead_of_guessing(client, services):
    first = chat(client, "What is the status of my payments and my KYC?")
    follow = chat(client, "and when did that happen?", conversation_id=first["conversation_id"])
    reply = follow["reply"]
    assert reply["clarification"]["options"] == ["payment", "KYC"]
    assert reply["text"].startswith("Do you mean your payment or KYC?")
    assert not any(c["type"] in ("payment", "kyc") for c in reply.get("cards", []))  # nothing guessed
    picked = chat(client, "the payment", conversation_id=first["conversation_id"])["reply"]
    assert picked["intents"] == ["payment_status"] and "TXN-2612-ALICE1" in picked["text"]


def test_follow_up_about_one_of_several_claims_asks_which(client, services):
    second_claim(services)
    first = chat(client, "Show me my claims")
    assert "You have 2 claims" in first["reply"]["text"]
    follow = chat(client, "when was it submitted?", conversation_id=first["conversation_id"])
    assert follow["reply"]["clarification"]["options"] == ["CLM-2612-AAAAAA", "CLM-2612-CCCCCC"]
    picked = chat(client, "the second one", conversation_id=first["conversation_id"])["reply"]
    assert "CLM-2612-CCCCCC is under review" in picked["text"]


def test_a_reference_with_nothing_to_refer_to_is_clarified(client, services):
    first = chat(client, "hello")
    follow = chat(client, "what is its status?", conversation_id=first["conversation_id"])
    assert follow["reply"]["clarification"]["options"] == ["claim", "policy", "payment", "KYC"]


def test_document_follow_up_stays_with_the_policy_assistant_thread(client, services):
    first = chat(client, "What is the waiting period for illness?")
    follow = chat(client, "does it apply to accidents?", conversation_id=first["conversation_id"])
    assert "policy_question" in follow["reply"]["intents"]
    assert services.assistant_calls[-1]["conversation_id"]  # the assistant condenses it with its own history


def test_coverage_follow_up_is_answered_from_the_policy_discussed(client, services):
    first = chat(client, "What are the details of my policy CW-HLT-2026-000021?")
    follow = chat(client, "Does it have a waiting period?", conversation_id=first["conversation_id"])
    reply = follow["reply"]
    assert "For your policy CW-HLT-2026-000021" in reply["text"]
    assert services.assistant_calls[-1]["plan_id"] == services.policies[21]["plan_id"]


def test_session_restore_keeps_the_topic_across_a_restart(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    restart_graph()
    follow = chat(client, "and when was it submitted?", conversation_id=first["conversation_id"])
    assert "CLM-2612-AAAAAA" in follow["reply"]["text"]


# ---------------------------------------------------------------- episodic memory
def test_a_new_chat_resolves_my_claim_from_last_time(client, services):
    second_claim(services)
    chat(client, "Where is my claim CLM-2612-CCCCCC?")
    services.claims[13]["status"] = "APPROVED"
    services.claims[13]["amount_approved"] = 9000.0
    new = chat(client, "What's the latest on my claim from last time?")  # a new conversation
    reply = new["reply"]
    assert "CLM-2612-CCCCCC is approved" in reply["text"]  # the current status, not the remembered one
    assert memory_note(new) == {"used": "earlier", "intents": ["claim_status"]}


def test_last_time_with_several_remembered_claims_asks_which(client, services):
    second_claim(services)
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    chat(client, "and CLM-2612-CCCCCC?", conversation_id=first["conversation_id"])
    new = chat(client, "What happened to my claim from last time?")
    assert new["reply"]["clarification"]["options"] == ["CLM-2612-AAAAAA", "CLM-2612-CCCCCC"]


def test_history_question_lists_requests_and_the_last_chat(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    chat(client, "I want to talk to a person", conversation_id=first["conversation_id"])
    before = len(services.calls)
    new = chat(client, "Did anyone from customer support get back to me?")
    reply = new["reply"]
    assert "support_history" in reply["intents"] and "human" not in reply["intents"]
    assert "escalation" not in reply  # asking about a request does not open another one
    assert "Your support request ESC-" in reply["text"] and "is open" in reply["text"]
    assert "In your last chat" in reply["text"] and "CLM-2612-AAAAAA" in reply["text"]
    assert "/agents/support/history" in owner_tools(services, before)  # the my_support_history tool's route
    assert "What is the latest on my claim from last time?" in " ".join(reply["next_steps"])
    with database.SessionLocal() as db:
        assert db.scalar(select(SupportEscalation).where(SupportEscalation.user_id == 5)).status == "OPEN"


def test_history_route_is_the_customers_own_and_never_shows_staff_notes(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    chat(client, "talk to a person", conversation_id=first["conversation_id"])
    esc = client.get("/agents/support/escalations", headers=ADMIN).json()[0]
    client.post(f"/agents/support/escalations/{esc['id']}/resolve", json={"note": "Called, INTERNAL-NOTE"},
                headers=ADMIN)  # fmt: skip
    chat(client, "What is my KYC status?", headers=BOB)
    mine = client.get("/agents/support/history", headers=ALICE).json()
    assert mine["retention_days"] == 90
    assert [c["refs"] for c in mine["conversations"]] == [{"claim_status": ["CLM-2612-AAAAAA"]}]
    assert mine["escalations"][0]["status"] == "RESOLVED"
    assert "INTERNAL-NOTE" not in json.dumps(mine) and "summary" not in json.dumps(mine)
    bobs = client.get("/agents/support/history", headers=BOB).json()
    assert "AAAAAA" not in json.dumps(bobs) and bobs["escalations"] == []
    assert client.get("/agents/support/history", headers=ADMIN).status_code == 403
    assert client.get("/agents/support/history").status_code == 401


def test_customers_never_see_each_others_memory(client, services):
    alice = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    body = {"message": "and when was it submitted?", "conversation_id": alice["conversation_id"]}
    r = client.post("/agents/support/chat", headers=BOB, json=body)
    assert r.status_code == 404  # Alice's conversation is unknown to Bob
    bob = chat(client, "What's the latest on my claim from last time?", headers=BOB)
    assert "AAAAAA" not in json.dumps(bob)  # Bob's earlier chats are his own (he has none with a claim)
    assert "CLM-2612-BBBBBB" in bob["reply"]["text"]  # his only claim, fetched as usual


def test_model_context_never_includes_earlier_chat_text(client, services):
    chat(client, "Where is my claim CLM-2612-AAAAAA? My phone is 9876543210")
    new = chat(client, "What's the latest on my claim from last time?")
    from app import runner

    conversation = runner.state_values(new["run_id"])["conversation"]
    assert conversation["recent"] == []  # a new chat: no earlier messages
    assert conversation["previous"]["refs"] == {"claim_status": ["CLM-2612-AAAAAA"]}
    assert "phone" not in json.dumps(conversation) and "9876543210" not in json.dumps(conversation)


# ---------------------------------------------------------------- retention
def _age(conversation_id: str, days: int) -> None:
    with database.SessionLocal() as db:
        db.execute(
            text("UPDATE support_conversations SET updated_at = :t WHERE id = :id"),
            {"t": datetime.now(UTC) - timedelta(days=days), "id": conversation_id},
        )
        db.commit()


def test_expired_memory_is_not_retrieved_or_resumed(client, services):
    old = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    _age(old["conversation_id"], 91)
    assert client.get("/agents/support/history", headers=ALICE).json()["conversations"] == []
    new = chat(client, "What's the latest on my claim from last time?")
    assert memory_note(new) is None  # nothing earlier within retention
    r = client.post("/agents/support/chat", headers=ALICE,
                    json={"message": "and then?", "conversation_id": old["conversation_id"]})  # fmt: skip
    assert r.status_code == 404  # an expired chat can't be continued; the app starts a new one


def test_retention_cleanup_deletes_old_memory_and_keeps_open_requests(client, services, monkeypatch):
    monkeypatch.setenv("SUPPORT_MEMORY_DAYS", "30")
    old = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    chat(client, "talk to a person", conversation_id=old["conversation_id"])
    keep = chat(client, "What is my KYC status?")
    _age(old["conversation_id"], 31)
    with database.SessionLocal() as db:
        db.execute(text("UPDATE support_conversations SET rag_conversation_id = 'rag-old' WHERE id = :id"),
                   {"id": old["conversation_id"]})  # fmt: skip
        db.execute(text("UPDATE agent_runs SET created_at = :t WHERE id = :id"),
                   {"t": datetime.now(UTC) - timedelta(days=31), "id": old["run_id"]})  # fmt: skip
        db.commit()
    result = memory.cleanup_if_due(force=True)
    assert result["conversations"] == 1 and result["checkpoints"] == 1 and result["resolved_requests"] == 0
    assert services.rag_purges[-1] == {"conversation_ids": ["rag-old"]}
    with database.SessionLocal() as db:
        assert db.get(SupportConversation, old["conversation_id"]) is None
        assert db.get(SupportConversation, keep["conversation_id"]) is not None
        assert db.scalar(select(SupportEscalation)).status == "OPEN"  # the team still has it
        assert db.get(AgentRun, old["run_id"]) is not None  # audit row kept
    assert get_checkpointer().get_tuple({"configurable": {"thread_id": old["run_id"]}}) is None


def test_resolved_requests_follow_the_retention_period(client, services):
    first = chat(client, "talk to a person")
    with database.SessionLocal() as db:
        esc = db.scalar(select(SupportEscalation))
        esc.status, esc.resolved_at = "RESOLVED", datetime.now(UTC) - timedelta(days=91)
        db.commit()
    assert client.get("/agents/support/history", headers=ALICE).json()["escalations"] == []
    assert memory.cleanup_if_due(force=True)["resolved_requests"] == 1
    assert first["conversation_id"]


# ---------------------------------------------------------------- clear chat history
def test_clear_history_removes_conversations_checkpoints_and_threads_but_keeps_requests_and_audit(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA and what is the waiting period for illness?")
    chat(client, "talk to a person", conversation_id=first["conversation_id"])
    bob = chat(client, "Where is my claim?", headers=BOB)
    r = client.delete("/agents/support/history", headers=ALICE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["conversations"] == 1 and body["checkpoints"] == 2 and body["kept_open_requests"][0].startswith("ESC-")
    assert services.rag_purges[-1] == {"user_id": 5}
    assert client.get("/agents/support/history", headers=ALICE).json()["conversations"] == []
    saver = get_checkpointer()
    assert saver.get_tuple({"configurable": {"thread_id": first["run_id"]}}) is None
    assert saver.get_tuple({"configurable": {"thread_id": bob["run_id"]}}) is not None  # Bob untouched
    with database.SessionLocal() as db:
        assert db.scalar(select(SupportConversation).where(SupportConversation.user_id == 6)) is not None
        esc = db.scalar(select(SupportEscalation).where(SupportEscalation.user_id == 5))
        assert esc.status == "OPEN" and esc.summary  # the team can still help
        run = db.get(AgentRun, first["run_id"])
        assert run is not None and run.summary["memory_cleared"] is True
        planned = [c for s in db.scalars(select(AgentStep).where(AgentStep.run_id == first["run_id"]))
                   for c in (s.detail or {}).get("planned") or []]  # fmt: skip
        assert planned and all(c["args"].get("question") in (None, "[cleared]") for c in planned)
        assert any(c["tool"] == "policy_answer" for c in planned)  # the audit still shows what ran
    r = client.post("/agents/support/chat", headers=ALICE,
                    json={"message": "and then?", "conversation_id": first["conversation_id"]})  # fmt: skip
    assert r.status_code == 404


def test_clear_history_changes_nothing_when_the_assistant_threads_cannot_be_deleted(client, services):
    first = chat(client, "Where is my claim CLM-2612-AAAAAA?")
    services.rag_down = True
    r = client.delete("/agents/support/history", headers=ALICE)
    assert r.status_code == 503
    with database.SessionLocal() as db:
        assert db.get(SupportConversation, first["conversation_id"]) is not None
    assert get_checkpointer().get_tuple({"configurable": {"thread_id": first["run_id"]}}) is not None


def test_only_customers_can_clear_their_own_history(client, services):
    assert client.delete("/agents/support/history", headers=ADMIN).status_code == 403
    assert client.delete("/agents/support/history").status_code == 401


# ---------------------------------------------------------------- migration of existing databases
def test_migration_adds_memory_columns_without_losing_rows(tmp_path):
    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    engine = create_engine(url)
    with engine.begin() as conn:  # the P4-P6 table, with a conversation in it
        conn.execute(text(
            "CREATE TABLE support_conversations (id VARCHAR(32) PRIMARY KEY, user_id INTEGER, "
            "rag_conversation_id VARCHAR(36), pending JSON, unresolved INTEGER, scope JSON, recent JSON, "
            "turns INTEGER, created_at DATETIME, updated_at DATETIME)"
        ))  # fmt: skip
        conn.execute(text("INSERT INTO support_conversations (id, user_id, recent, turns, created_at, updated_at) "
                          "VALUES ('c1', 5, '[\"where is my claim\"]', 1, '2026-12-01', '2026-12-01')"))  # fmt: skip
    old = Database(url)
    assert memory.migrate(old) == ["topic", "topics", "refs", "outcome"]
    assert memory.migrate(old) == []  # idempotent
    columns = {c["name"] for c in inspect(old.engine).get_columns("support_conversations")}
    assert {"topic", "topics", "refs", "outcome", "recent"} <= columns
    with old.engine.connect() as conn:
        row = conn.execute(text("SELECT user_id, recent, turns, refs FROM support_conversations")).one()
    assert row == (5, '["where is my claim"]', 1, None)
