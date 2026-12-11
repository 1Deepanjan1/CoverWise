"""Regression tests for the deploy health gate (scripts/deploy/lib.sh `wait_healthy`), with a fake `curl`.

Deployment, rollback and restore only count as healthy when the gateway's OVERALL /health/services status is ok.
The helper used to accept "status":"ok" anywhere in the body, which every healthy service's own entry contains, so
a degraded stack (one service down or still starting) passed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from test_publish_images import BASH

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not available")


def health(overall: str, **services: str) -> str:
    """A /health/services body as the gateway returns it (compact JSON, overall status first)."""
    entries = {name: {"status": status, "database": "ok"} for name, status in services.items()}
    body = {"status": overall, "gateway": "ok", "services": entries}
    return json.dumps(body, separators=(",", ":"))


HEALTHY = health("ok", auth="ok", claims="ok", agent="ok")
DEGRADED = health("degraded", auth="ok", claims="ok", agent="down")  # contains a service's "status":"ok"
DB_DEGRADED = health("degraded", auth="ok", claims="degraded")

FAKE_CURL = r"""#!/usr/bin/env bash
S="$(dirname "$0")/../state"
echo "curl $*" >> "$S/curl.log"
if [[ -f "$S/down" ]]; then echo "curl: (7) Failed to connect to 127.0.0.1 port 8000" >&2; exit 7; fi
cat "$S/body"
"""


@pytest.fixture()
def sandbox(tmp_path):
    app, bin_dir, state = tmp_path / "app", tmp_path / "bin", tmp_path / "state"
    (app / "scripts").mkdir(parents=True)
    bin_dir.mkdir()
    state.mkdir()
    shutil.copytree(ROOT / "scripts/deploy", app / "scripts/deploy")
    (bin_dir / "curl").write_bytes(FAKE_CURL.encode())  # LF line endings on every OS
    return tmp_path


def run(sandbox: Path, snippet: str, body: str | None) -> tuple[int, str]:
    state = sandbox / "state"
    (state / "curl.log").write_text("", encoding="utf-8")
    (state / "down").unlink(missing_ok=True)
    if body is None:
        (state / "down").write_text("", encoding="utf-8")
    else:
        (state / "body").write_text(body, encoding="utf-8")
    script = (
        'cd "$(dirname "$0")/app" && chmod +x ../bin/* && export PATH="$(cd ../bin && pwd):$PATH" '
        f"&& source scripts/deploy/lib.sh && {snippet}"
    )
    (sandbox / "run.sh").write_bytes(script.encode())
    proc = subprocess.run([BASH, str(sandbox / "run.sh")], capture_output=True, text=True, timeout=60)  # noqa: S603
    return proc.returncode, proc.stdout + proc.stderr


def curl_calls(sandbox: Path) -> int:
    return len((sandbox / "state/curl.log").read_text(encoding="utf-8").splitlines())


def test_healthy_gateway_passes(sandbox):
    rc, out = run(sandbox, "wait_healthy 10", HEALTHY)
    assert rc == 0, out
    assert "healthy:" in out
    assert curl_calls(sandbox) == 1


@pytest.mark.parametrize("body", [DEGRADED, DB_DEGRADED], ids=["service-down", "database-degraded"])
def test_degraded_gateway_fails_even_when_some_services_are_ok(sandbox, body):
    assert '"status":"ok"' in body  # the text the old check matched
    rc, out = run(sandbox, "wait_healthy 1", body)
    assert rc == 1, out
    assert "healthy:" not in out
    assert "last health response:" in out and '"status":"degraded"' in out


def test_unavailable_gateway_fails(sandbox):
    rc, out = run(sandbox, "wait_healthy 1", None)
    assert rc == 1, out
    assert "last health response: <none>" in out
    assert curl_calls(sandbox) >= 1


@pytest.mark.parametrize(
    ("body", "ok"),
    [(HEALTHY, True), (DEGRADED, False), (DB_DEGRADED, False), ("", False), ("<html>502 Bad Gateway</html>", False),
     ('{"status":"ok","service":"api-gateway"}', False)],  # /health of the gateway alone is not the overall status
    ids=["healthy", "degraded", "db-degraded", "empty", "html-error", "gateway-only"],
)  # fmt: skip
def test_health_ok_reads_only_the_overall_status(sandbox, body, ok):
    rc, out = run(sandbox, 'health_ok "$(cat ../state/body)"', body)
    assert rc == (0 if ok else 1), out


def test_deploy_rollback_and_restore_use_the_shared_gate():
    deploy = ROOT / "scripts/deploy"
    for name in ("deploy.sh", "rollback.sh", "restore.sh"):
        text = (deploy / name).read_text(encoding="utf-8")
        assert 'source "$(dirname "$0")/lib.sh"' in text, name
        assert "wait_healthy" in text, name
    for path in deploy.glob("*.sh"):  # no script keeps its own loose health match
        text = path.read_text(encoding="utf-8")
        assert '*\'"status":"ok"\'*' not in text, path.name
        if path.name != "lib.sh":
            assert "/health/services" not in text, path.name
