"""Live, two phases around a restart: a paused agent workflow survives restarts, and the core app is unaffected.

Run by scripts/ci/live-tests.sh (and by hand, natively) with AGENT_RESTART_STATE=<file>:
  AGENT_RESTART_PHASE=prepare  - a customer files a claim; an admin starts an advisory claim review, which pauses at
                                 human review (LangGraph interrupt, checkpoint written). Ids and tokens go to the file.
  ... restart the databases (postgres, knowledge-db) and the services, agent-service included ...
  AGENT_RESTART_PHASE=verify   - the run is still waiting with its evidence (restored from the checkpoint), the claim
                                 and policy are unchanged and readable, a person decides on the existing endpoint, and
                                 the resumed run completes and records that decision.
Without AGENT_RESTART_PHASE both tests are skipped: they only make sense around a restart.
Fake AI provider only; all data is fictional; the state file holds throwaway test tokens of a disposable stack.
"""

import json
import os
from pathlib import Path

import pytest

from tests.conftest import API, register_customer
from tests.e2e.test_agents import _claim, _wait_run
from tests.e2e.test_claim_documents import _active_policy

PHASE = os.getenv("AGENT_RESTART_PHASE", "")
STATE = Path(os.getenv("AGENT_RESTART_STATE", "agent-restart-state.json"))


@pytest.mark.skipif(PHASE != "prepare", reason="runs only before a restart (AGENT_RESTART_PHASE=prepare)")
def test_prepare_a_paused_agent_workflow(http, admin_headers):
    _, h = register_customer(http, "Ishaan Kapoor")
    policy = _active_policy(http, h, insured="Ishaan Kapoor")
    claim = _claim(http, h, policy)
    r = http.post(
        f"{API}/agents/cases", headers=admin_headers, json={"kind": "claim_review", "subject_id": claim["id"]}
    )
    assert r.status_code == 202, r.text
    run = _wait_run(http, r.json()["id"], admin_headers)
    assert run["status"] == "WAITING_REVIEW", run
    STATE.write_text(
        json.dumps(
            {
                "run_id": run["id"],
                "claim_id": claim["id"],
                "policy_id": policy["id"],
                "customer": h,
                "evidence": sorted(run["state"]["evidence"]),
                "completed_agents": run["state"]["completed_agents"],
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.skipif(PHASE != "verify", reason="runs only after a restart (AGENT_RESTART_PHASE=verify)")
def test_paused_workflow_and_core_data_survive_the_restart(http, admin_headers):
    saved = json.loads(STATE.read_text(encoding="utf-8"))
    h, run_id, claim_id = saved["customer"], saved["run_id"], saved["claim_id"]

    # the paused run, its shared state and its open review step are all still there
    run = http.get(f"{API}/agents/runs/{run_id}", headers=admin_headers).json()
    assert run["status"] == "WAITING_REVIEW", run
    assert sorted(run["state"]["evidence"]) == saved["evidence"]
    assert run["state"]["completed_agents"] == saved["completed_agents"]
    tasks = http.get(f"{API}/agents/review-tasks", headers=admin_headers)
    assert tasks.status_code == 200, tasks.text
    assert any(t["run_id"] == run_id and t["status"] == "OPEN" for t in tasks.json()), tasks.json()

    # core application: the customer's policy and claim survived, unchanged by the agents
    policy = http.get(f"{API}/policies/{saved['policy_id']}", headers=h)
    assert policy.status_code == 200 and policy.json()["status"] == "ACTIVE", policy.text
    claim = http.get(f"{API}/claims/{claim_id}", headers=h)
    assert claim.status_code == 200 and claim.json()["status"] == "SUBMITTED", claim.text
    assert any(c["id"] == claim_id for c in http.get(f"{API}/claims", headers=h).json())

    # a person decides on the existing endpoint; the restored graph resumes and records that decision
    for body in ({"action": "start_review"}, {"action": "reject", "remarks": "Fictional: not covered (restart test)."}):
        r = http.post(f"{API}/claims/{claim_id}/review", headers=admin_headers, json=body)
        assert r.status_code == 200, r.text
    done = http.post(f"{API}/agents/runs/{run_id}/resume", headers=admin_headers, json={"agreed": False})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED", done.text
    final = http.get(f"{API}/agents/runs/{run_id}", headers=admin_headers).json()
    assert final["state"]["hitl"]["observed_outcome"] == "REJECTED"
    assert any(s["node"] == "record_outcome" for s in final["steps"])
    STATE.unlink()
