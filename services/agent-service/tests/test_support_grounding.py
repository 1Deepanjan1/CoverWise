"""P5: policy-specific grounding in the Customer Support Agent. A question about the customer's OWN cover is answered
from their plan's documents only (citations carry the source plan); several matching policies -> a clarifying
question; another plan's wording is never presented as the customer's cover; citations and refusals are kept."""

from coverwise_common.testing import auth_header

ALICE = auth_header(5)  # policy 21: plan 3 "Aster Care Plus", health, ACTIVE
BOB = auth_header(6)  # policy 22: plan 4 "Kestrel Shield", health, ACTIVE
CAROL = auth_header(7)  # no policies

WAITING = "The initial waiting period is 30 days from the policy start date, except for accidents [1]."


def chat(client, message, headers=ALICE, **extra):
    r = client.post("/agents/support/chat", json={"message": message, **extra}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def cited(plan_id, title="Some Plan Policy Wording", n=1):
    return {"n": n, "document_id": 40 + n, "title": title, "section": "4. Waiting periods", "page_from": 1,
            "page_to": 1, "plan_id": plan_id}  # fmt: skip


def answer(*citations):
    return {"answer": WAITING, "refused": False, "reason": None, "citations": list(citations)}


def add_policy(services, pid, plan_id, plan_name, category, user_id=5, status="ACTIVE"):
    services.policies[pid] = {**services.policies[21], "id": pid, "user_id": user_id, "plan_id": plan_id,
                              "plan_name": plan_name, "category": category, "status": status,
                              "policy_number": f"CW-{category[:3].upper()}-2026-0000{pid}"}  # fmt: skip


def test_my_policy_question_is_scoped_to_the_customers_only_active_plan(client, services):
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert services.assistant_calls[-1]["plan_id"] == 3 and services.assistant_calls[-1]["category"] == "health"
    assert reply["text"].startswith("For your policy CW-HLT-2026-000021 · Aster Care Plus:")
    assert "30 days" in reply["text"] and reply["citations"][0]["plan_id"] == 3 and reply["answered"] is True


def test_several_active_policies_get_a_clarifying_question_then_the_chosen_plan(client, services):
    add_policy(services, 23, 4, "Kestrel Shield", "health")
    first = chat(client, "What is the waiting period on my policy?")
    reply = first["reply"]
    assert services.assistant_calls == []  # no answer from any plan before we know which policy
    assert (
        reply["clarification"]["question"] == "You have more than one active policy. Which one is your question about?"
    )
    assert reply["clarification"]["options"] == [
        "CW-HLT-2026-000021 · Aster Care Plus",
        "CW-HEA-2026-000023 · Kestrel Shield",
    ]
    assert "citations" not in reply and "30 days" not in reply["text"]

    second = chat(client, "CW-HEA-2026-000023 · Kestrel Shield", conversation_id=first["conversation_id"])["reply"]
    asked = services.assistant_calls[-1]
    assert asked["plan_id"] == 4 and "waiting period" in asked["message"]  # the original question, restored
    assert second["text"].startswith("For your policy CW-HEA-2026-000023 · Kestrel Shield:")
    assert second["citations"][0]["plan_id"] == 4 and second["intents"] == ["policy_question"]


def test_clarification_can_be_answered_by_ordinal_or_plan_name(client, services):
    add_policy(services, 23, 4, "Kestrel Shield", "health")
    first = chat(client, "am I covered during the waiting period?")
    assert first["reply"]["clarification"]
    picked = chat(client, "kestrel", conversation_id=first["conversation_id"])["reply"]
    assert services.assistant_calls[-1]["plan_id"] == 4 and "Kestrel Shield" in picked["text"]
    again = chat(client, "Does my plan have a waiting period?", conversation_id=first["conversation_id"])
    picked = chat(client, "the first one", conversation_id=again["conversation_id"])["reply"]
    assert services.assistant_calls[-1]["plan_id"] == 3 and "Aster Care Plus" in picked["text"]


def test_category_word_or_policy_number_picks_the_policy_without_asking(client, services):
    add_policy(services, 24, 9, "BlueHarbor Trip Secure", "travel")
    chat(client, "What is the waiting period in my health policy?")
    assert services.assistant_calls[-1]["plan_id"] == 3
    chat(client, "Does CW-TRA-2026-000024 have a waiting period on my policy?")
    assert services.assistant_calls[-1]["plan_id"] == 9


def test_the_plan_page_the_customer_is_on_picks_among_their_policies(client, services):
    add_policy(services, 23, 4, "Kestrel Shield", "health")
    reply = chat(client, "Does my policy have a waiting period?", plan_id=4)["reply"]
    assert services.assistant_calls[-1]["plan_id"] == 4 and "clarification" not in reply


def test_another_plans_wording_is_never_presented_as_the_customers_cover(client, services):
    services.answers["waiting"] = answer(cited(3, "Aster Care Plus Policy Wording"), cited(99, "Other Plan Wording", 2))
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert "won't guess or quote another plan's terms" in reply["text"]
    assert "citations" not in reply and "30 days" not in reply["text"] and reply["answered"] is False


def test_general_documents_are_labelled_when_the_plan_wording_is_not_cited(client, services):
    services.answers["waiting"] = answer(cited(None, "CoverWise Claims Guide"))
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert "not your plan's own wording" in reply["text"] and reply["citations"][0]["plan_id"] is None
    services.answers["waiting"] = answer(cited(3, "Aster Care Plus Policy Wording"), cited(None, "Claims Guide", 2))
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert "Part of this comes from general CoverWise documents" in reply["text"]


def test_general_question_names_plans_the_customer_does_not_hold(client, services):
    reply = chat(client, "What is the waiting period?", headers=BOB)["reply"]  # Bob holds plan 4; the search finds 3
    assert "plan_id" not in services.assistant_calls[-1]
    assert "These sources describe Aster Care Plus Policy Wording, which is not a plan you hold" in reply["text"]
    assert reply["citations"][0]["plan_id"] == 3 and reply["answered"] is True
    own = chat(client, "What is the waiting period?")["reply"]  # Alice holds plan 3: no note
    assert "not a plan you hold" not in own["text"] and "For your policy" not in own["text"]


def test_no_active_policy_or_unavailable_policies_are_said_plainly(client, services):
    reply = chat(client, "Am I covered during the waiting period?", headers=CAROL)["reply"]
    assert reply["text"].startswith("You don't have an active policy with us, so this is general information")
    assert "plan_id" not in services.assistant_calls[-1]
    services.policies[21]["status"] = "EXPIRED"
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert reply["text"].startswith("You don't have an active policy with us")
    services.policies[21]["status"] = "ACTIVE"
    services.down.add("policy")
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert reply["text"].startswith("I couldn't load your policies just now, so this is general information")


def test_answers_without_citations_and_refusals_stay_refused(client, services):
    services.answers["waiting"] = {"answer": "Probably 30 days.", "refused": False, "reason": None, "citations": []}
    reply = chat(client, "Does my policy have a waiting period?")["reply"]
    assert "won't guess" in reply["text"] and "Probably" not in reply["text"] and "citations" not in reply
    reply = chat(client, "Does my policy cover space travel?")["reply"]  # the assistant refuses this
    assert "won't guess" in reply["text"] and "citations" not in reply


def test_pending_policy_question_does_not_capture_an_unrelated_next_message(client, services):
    add_policy(services, 23, 4, "Kestrel Shield", "health")
    first = chat(client, "Does my policy have a waiting period?")
    nxt = chat(client, "Where is my claim?", conversation_id=first["conversation_id"])["reply"]
    assert nxt["intents"] == ["claim_status"] and "CLM-2612-AAAAAA" in nxt["text"]
    assert services.assistant_calls == []
