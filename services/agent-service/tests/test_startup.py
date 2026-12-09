"""The checkpointer and graph are built at startup, never lazily inside a request.

Regression (CI run 5): built lazily, the PostgreSQL checkpointer's setup() (CREATE INDEX CONCURRENTLY, which waits for
older open transactions) ran while a status request held a database transaction and waited for the graph lock, so
agent requests hung until the gateway answered 503.
"""

from conftest import restart_graph
from fastapi.testclient import TestClient

from app import checkpoint, graph
from app.main import app
from coverwise_common.testing import auth_header


def test_graph_and_checkpointer_are_ready_before_the_first_request(services):
    restart_graph()
    assert graph._graph is None and checkpoint._saver is None
    with TestClient(app) as c:
        # startup alone (no request yet) has built both
        assert graph._graph is not None and checkpoint._saver is not None
        built = graph._graph
        assert c.get("/health").status_code == 200
        assert graph._graph is built  # requests reuse it; setup() never runs inside a request


def test_requests_do_not_build_the_checkpointer(services, monkeypatch):
    with TestClient(app) as c:

        def no_setup_in_requests(*_a, **_k):
            raise AssertionError("checkpointer built inside a request")

        monkeypatch.setattr(checkpoint, "_sqlite", no_setup_in_requests)
        monkeypatch.setattr(checkpoint, "_postgres", no_setup_in_requests)
        # a support message runs the whole graph inside the request: it must reuse the one built at startup
        r = c.post("/agents/support/messages", json={"message": "status of my claims"}, headers=auth_header(5))
        assert r.status_code == 200, r.text
