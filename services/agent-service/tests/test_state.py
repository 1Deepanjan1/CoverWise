"""Shared-state building blocks: the dedup reducer used across subgraph hand-offs, and run budgets."""

import time

from app.state import Budget, append_unique, merge_dict


def test_append_unique_keeps_order_and_drops_items_a_subgraph_returns_again():
    parent = [{"id": "a", "v": 1}, {"id": "b", "v": 2}]
    from_subgraph = [{"id": "a", "v": 1}, {"id": "b", "v": 2}, {"id": "c", "v": 3}]
    assert append_unique(parent, from_subgraph) == [{"id": "a", "v": 1}, {"id": "b", "v": 2}, {"id": "c", "v": 3}]
    assert append_unique(["kyc_agent"], ["kyc_agent", "fraud_agent"]) == ["kyc_agent", "fraud_agent"]
    assert append_unique(None, [{"call_id": "x"}, {"call_id": "x"}]) == [{"call_id": "x"}]


def test_merge_dict_lets_later_evidence_win():
    assert merge_dict({"a": 1}, {"a": 2, "b": 3}) == {"a": 2, "b": 3}


def test_budget_limits():
    future = time.time() + 60
    assert Budget(max_steps=3, max_tool_calls=2, deadline=future).exhausted() is None
    assert Budget(max_steps=3, max_tool_calls=2, deadline=future, steps=3).exhausted() == "STEP_LIMIT"
    assert Budget(max_steps=3, max_tool_calls=2, deadline=future, tool_calls=2).exhausted() == "TOOL_CALL_LIMIT"
    assert Budget(max_steps=3, max_tool_calls=2, deadline=time.time() - 1).exhausted() == "TIME_LIMIT"
