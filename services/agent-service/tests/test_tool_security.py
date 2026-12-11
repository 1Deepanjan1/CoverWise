"""Agents can only read, only through their own tools, only within their case, and only with the right role."""

import os
import re
from pathlib import Path

import pytest

from app import graph, tools
from app.state import AgentContext, ToolCall
from coverwise_common.testing import auth_header

APP_DIR = Path(__file__).resolve().parents[1] / "app"
ADMIN = auth_header(1, "admin")
ALICE = auth_header(5)


def admin_state(subject_type="claim", subject_id=11, evidence=None):
    return {
        "actor": {"user_id": 1, "role": "admin"},
        "subject": {"type": subject_type, "id": subject_id},
        "evidence": evidence or {},
    }


def call(tool, agent, **args):
    return ToolCall(id="t1", agent=agent, tool=tool, args=args)


# ---------------------------------------------------------------- the registry itself
def test_every_registered_tool_is_read_only():
    for tool in tools.REGISTRY.all():
        posts = {("rag", "/internal/search"), ("rag", "/assistant/chat")}  # wording search; the policy assistant
        assert tool.method == "GET" or (tool.service, tool.path) in posts, tool.name
        if (tool.service, tool.path) == ("rag", "/assistant/chat"):  # only the support agent, with the customer's token
            assert tool.agents == {"support_agent"} and tool.scope == "owner", tool.name
        if (tool.service, tool.path) == ("payment", "/payments"):  # the customer's own history, read-only
            assert (tool.method, tool.scope, tool.agents) == ("GET", "owner", {"support_agent"}), tool.name
            continue
        assert not tools._decision_route(tool.path), tool.name


@pytest.mark.parametrize(
    ("method", "service", "path", "scope"),
    [
        ("POST", "claims", "/claims/{claim_id}/review", "owner"),  # claim decision
        ("GET", "customer", "/internal/customers/kyc/{submission_id}/review", "admin"),  # decision path, even as GET
        ("POST", "payment", "/payments", "owner"),  # money movement
        ("GET", "policy", "/internal/policies/{policy_id}/activate", "admin"),
        ("GET", "claims", "/claims/admin/all", "owner"),  # admin-wide listing
        ("GET", "claims", "/internal/claims/{claim_id}/review-bundle", "owner"),  # customer tool on an internal route
        ("GET", "claims", "/claims/{claim_id}", "admin"),  # admin tool on a public route
        ("GET", "payment", "/payments/{payment_id}/retry-activation", "owner"),  # only GET /payments is exempt
        ("GET", "payment", "/payments/admin/all", "owner"),
        ("POST", "rag", "/assistant/feedback", "owner"),  # only the answer endpoint may be POSTed
        ("GET", "policy", "/policies/{policy_id}/cancel", "owner"),
    ],
)
def test_write_and_decision_tools_cannot_be_registered(method, service, path, scope):
    bad = tools.Tool("bad", "bad", frozenset({"claim_agent"}), scope, service, path, method=method)
    with pytest.raises(ValueError):
        tools.ToolRegistry([bad])


def test_agent_code_never_calls_write_methods_directly():
    source = "\n".join(p.read_text(encoding="utf-8") for p in APP_DIR.glob("*.py") if p.name != "memory.py")
    assert not re.search(r"call_service\(\s*\"(POST|PUT|PATCH|DELETE)\"", source)
    routes_removed = source.replace("router.post(", "").replace("router.delete(", "")  # route decorators, not calls
    assert not re.search(r"\.(post|put|patch|delete)\(", routes_removed)
    # the only outbound HTTP path is tools.transport, used by tools.execute
    assert source.count("transport(") == 2  # definition + the single call in execute()


def test_memory_makes_one_outbound_call_only_to_delete_the_customers_assistant_threads():
    """P7 "Clear chat history" and retention delete the customer's own assistant threads in rag-service. That is
    the only outbound call outside the tool executor: one internal path, never reachable by an agent or a model."""
    source = (APP_DIR / "memory.py").read_text(encoding="utf-8")
    assert not re.search(r"call_service\(|httpx|\.(post|put|patch|delete)\(", source)
    calls = re.findall(r"transport\(([^)]*)\)", source)
    assert len(calls) == 1
    assert calls[0].startswith('"POST", "rag", "/internal/conversations/purge"')
    assert "memory" not in "".join(t.name for t in tools.REGISTRY.all())  # no tool can trigger it


def test_allow_lists_and_model_tool_specs_follow_agent_roles():
    names = {agent: {t.name for t in tools.REGISTRY.for_agent(agent)} for agent in tools.REGISTRY_AGENTS}
    assert names["kyc_agent"] == {"kyc_submission_summary", "kyc_assessment", "customer_kyc_status"}
    assert names["support_agent"] == {
        "my_claims", "my_claim", "my_claim_documents", "my_kyc", "my_policies", "my_policy", "my_payments",
        "policy_answer", "my_support_history",
    }  # fmt: skip
    support_tools = [tools.REGISTRY.get(n) for n in names["support_agent"]]
    assert all(t.scope == "owner" and not t.path.startswith("/internal/") for t in support_tools)
    assert not names["support_agent"] & (names["claim_agent"] | names["kyc_agent"] | names["fraud_agent"])
    spec = tools.REGISTRY.specs("claim_agent")
    assert {s["function"]["name"] for s in spec} == names["claim_agent"]
    assert all(s["type"] == "function" and "properties" in s["function"]["parameters"] for s in spec)


# ---------------------------------------------------------------- the executor's checks
@pytest.mark.parametrize(
    ("state", "tool_call", "token", "code"),
    [
        (admin_state(), call("claim_review_bundle", "kyc_agent", claim_id=11), None, "TOOL_NOT_ALLOWED"),
        (admin_state(), call("delete_everything", "claim_agent"), None, "TOOL_UNKNOWN"),
        (
            {**admin_state(), "actor": {"user_id": 5, "role": "customer"}},
            call("claim_review_bundle", "claim_agent", claim_id=11),
            "tok",
            "ROLE_FORBIDDEN",
        ),
        (admin_state(), call("my_claims", "support_agent"), "tok", "ROLE_FORBIDDEN"),
        (
            {**admin_state(), "actor": {"user_id": 5, "role": "customer"}},
            call("my_claims", "support_agent"),
            None,
            "NO_USER_TOKEN",
        ),
        (admin_state(), call("claim_review_bundle", "claim_agent", claim_id=12), None, "OUT_OF_SCOPE"),
        (admin_state(), call("policy_details", "claim_agent", policy_id=21), None, "OUT_OF_SCOPE"),  # not in evidence
        (admin_state(), call("claim_review_bundle", "claim_agent", claim_id="11; DROP"), None, "BAD_ARGUMENTS"),
        (admin_state(), call("claim_review_bundle", "claim_agent", claim_id=11, extra=1), None, "BAD_ARGUMENTS"),
        (admin_state("kyc_submission", 31), call("customer_kyc_status", "kyc_agent", user_id=6), None, "OUT_OF_SCOPE"),
    ],
)
def test_executor_refuses_calls_outside_the_agents_permissions(services, state, tool_call, token, code):
    result, evidence = tools.execute(tool_call, state, token)
    assert result["ok"] is False and result["error"] == code
    assert evidence == {} and services.calls == []  # refused before any request is made


def test_ids_found_in_evidence_become_reachable_and_nothing_else(services):
    state = admin_state()
    _, gathered = tools.execute(call("claim_review_bundle", "claim_agent", claim_id=11), state)
    state["evidence"] = gathered
    ok, _ = tools.execute(call("policy_details", "claim_agent", policy_id=21), state)
    other, _ = tools.execute(call("policy_details", "claim_agent", policy_id=22), state)
    assert ok["ok"] is True and other["error"] == "OUT_OF_SCOPE"


def test_policy_details_drop_personal_names(services):
    state = admin_state(evidence={"b": {"source": "claim_review_bundle", "data": {"claim": {"policy_id": 21}}}})
    _, gathered = tools.execute(call("policy_details", "claim_agent", policy_id=21), state)
    data = next(iter(gathered.values()))["data"]
    assert "insured_name" not in data and "nominee_name" not in data and data["sum_insured"] == 500000.0


# ---------------------------------------------------------------- authorization at the API
def test_admin_endpoints_need_an_admin(client):
    assert client.post("/agents/cases", json={"kind": "claim_review", "subject_id": 11}).status_code == 401
    for method, path, body in [
        ("post", "/agents/cases", {"kind": "claim_review", "subject_id": 11}),
        ("get", "/agents/runs", None),
        ("get", "/agents/review-tasks", None),
        ("get", "/agents/tools", None),
        ("post", "/agents/runs/abc/resume", {"agreed": True}),
    ]:
        kwargs = {"json": body} if body else {}
        assert getattr(client, method)(path, headers=ALICE, **kwargs).status_code == 403, path


def test_customers_cannot_start_admin_cases_even_inside_the_graph(services):
    """Defense in depth: the supervisor refuses an admin case from a customer actor, before any tool runs."""
    state = {
        "run_id": "",
        "case_kind": "claim_review",
        "subject": {"type": "claim", "id": 11},
        "actor": {"user_id": 5, "role": "customer"},
        "evidence": {},
        "budget": {"max_steps": 10, "max_tool_calls": 5, "deadline": 9e12, "steps": 0, "tool_calls": 0},
    }
    out = graph.build_graph().invoke(state, context=AgentContext(user_token="tok"))
    assert [e["code"] for e in out["errors"]] == ["ADMIN_ONLY"]
    assert services.calls == [] and "draft" not in out


def test_admins_cannot_use_the_customer_support_agent(client):
    r = client.post("/agents/support/messages", json={"message": "claim status"}, headers=ADMIN)
    assert r.status_code == 403


def test_unknown_case_kinds_are_rejected(client):
    r = client.post("/agents/cases", json={"kind": "approve_claim", "subject_id": 11}, headers=ADMIN)
    assert r.status_code == 422


def test_external_tracing_is_off_and_checkpoints_are_strict():
    assert os.environ["LANGSMITH_TRACING"] == "false" and os.environ["LANGCHAIN_TRACING_V2"] == "false"
    assert os.environ["LANGGRAPH_STRICT_MSGPACK"] == "true"


def test_health(client):
    body = client.get("/health").json()
    assert body == {"status": "ok", "service": "agent-service", "database": "up"}
