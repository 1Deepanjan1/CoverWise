"""Sanitized GitHub Actions annotations (scripts/ci/annotate.py) and the CI CORS configuration.

Run 47819649150 failed one live test (test_cors_restricted) and the cause was only visible in the signed-in step
log; failures are now summarised as annotations on the public run page, with secrets and token-shaped values
removed and workflow-command injection prevented."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ci_annotate", ROOT / "scripts/ci/annotate.py")
annotate = importlib.util.module_from_spec(SPEC)
sys.modules["ci_annotate"] = annotate
SPEC.loader.exec_module(annotate)

# fixtures are assembled at runtime so repository secret scanners do not flag them
FAKE_PASSWORD = "Gen" + "eratedPw" + "9x7Q-A1"
FAKE_JWT = ".".join(["eyJ" + "hbGciOiJIUzI1NiJ9", "eyJ" + "zdWIiOiIxMjM0NTYifQ", "abcdefghijklmnop"])
FAKE_HUB = "dckr_" + "pat_" + "A1b2C3d4E5f6G7h8"
FAKE_DB_PW = "S3c" + "retPw"
FAKE_ASSIGNED = "abc" + "def123456"
KEY_MARKER = "OPENSSH " + "PRIVATE " + "KEY"
FAKE_KEY_BLOCK = f"-----BEGIN {KEY_MARKER}-----\nAAAA\n-----END {KEY_MARKER}-----"


@pytest.fixture()
def env_file(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        f"ADMIN_PASSWORD={FAKE_PASSWORD}\nJWT_SECRET=jwt-secret-value-123456\nADMIN_EMAIL=admin@coverwise.test\n"
        "AI_PROVIDER=fake\nCORS_ORIGINS=https://localhost\n",
        encoding="utf-8",
    )
    return path


def test_env_secret_values_are_loaded_but_not_plain_settings(env_file):
    values = annotate.env_secret_values(env_file)
    assert FAKE_PASSWORD in values and "jwt-secret-value-123456" in values
    assert "fake" not in values and "admin@coverwise.test" not in values


@pytest.mark.parametrize(
    "raw",
    [
        f"login failed for admin with {FAKE_PASSWORD}",
        f"Authorization: Bearer {FAKE_JWT}",
        f"token {FAKE_JWT} rejected",
        f"docker login used {FAKE_HUB}",
        "postgresql+psycopg://cw_auth:" + FAKE_DB_PW + "@postgres:5432/coverwise_auth",
        "AUTH_DB_" + "PASSWORD=" + FAKE_ASSIGNED + " was wrong",
        '{"access_token": "abc.def.ghi", "detail": "x"}',
        FAKE_KEY_BLOCK,
    ],
)
def test_secrets_and_tokens_are_redacted(env_file, raw):
    out = annotate.sanitize(raw, annotate.env_secret_values(env_file))
    for leaked in (FAKE_PASSWORD, FAKE_JWT, FAKE_HUB, FAKE_DB_PW, FAKE_ASSIGNED, "abc.def.ghi", "AAAA"):
        assert leaked not in out, (raw, out)
    assert "***" in out


def test_ordinary_failure_text_is_kept(env_file):
    msg = "AssertionError: assert None == 'http://localhost:5173' (status 400)"
    assert annotate.sanitize(msg, annotate.env_secret_values(env_file)) == msg


def test_messages_are_one_short_line():
    out = annotate.sanitize("a\nb\r\nc   d" + "x" * 1000, [])
    assert "\n" not in out and "\r" not in out and len(out) <= annotate.MAX_MESSAGE


def test_workflow_command_injection_is_impossible():
    cmd = annotate.command("broken\n::add-mask::x\r\n100% done", "title: a, b", file="tests/a,b.py")
    # GitHub only treats "::" at the START of a line as a command: one line, so the text can't start another one
    assert "\n" not in cmd and "\r" not in cmd and len(cmd.splitlines()) == 1
    assert cmd.index("::add-mask::") > cmd.index("::broken") > 0
    assert cmd.startswith("::error file=tests/a%2Cb.py,title=title%3A a%2C b::")
    assert cmd.endswith("100%25 done")


def run_cli(args, github: bool, cwd=ROOT):
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
    if github:
        env["GITHUB_ACTIONS"] = "true"
    return subprocess.run(  # noqa: S603 - fixed local command
        [sys.executable, str(ROOT / "scripts/ci/annotate.py"), *args],
        capture_output=True, text=True, env=env, cwd=cwd, timeout=60,
    )  # fmt: skip


def test_cli_is_silent_outside_github_actions(env_file):
    proc = run_cli(["--env-file", str(env_file), "error", "something failed"], github=False)
    assert proc.returncode == 0 and proc.stdout == ""


def test_cli_error_annotation_is_sanitized(env_file):
    proc = run_cli(["--env-file", str(env_file), "error", "--title", "Live", f"bad password {FAKE_PASSWORD}"], True)
    assert proc.returncode == 0
    assert proc.stdout.strip() == "::error title=Live::bad password ***"


def test_cli_junit_annotations_point_at_the_test_and_hide_secrets(env_file, tmp_path):
    xml = tmp_path / "junit.xml"
    xml.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="3" failures="1" errors="1">
<testcase classname="tests.integration.test_authz" name="test_cors_restricted">
  <failure message="AssertionError: assert None == 'http://localhost:5173'">long traceback</failure>
</testcase>
<testcase classname="tests.test_kyc" name="test_upload">
  <error message="">Traceback...\nRuntimeError: login with {FAKE_PASSWORD} failed</error>
</testcase>
<testcase classname="tests.test_ok" name="test_fine"/>
</testsuite></testsuites>""",
        encoding="utf-8",
    )
    proc = run_cli(["--env-file", str(env_file), "junit", str(xml), "--path-prefix", "services/x/"], True)
    lines = proc.stdout.strip().splitlines()
    assert proc.returncode == 0 and len(lines) == 2
    assert lines[0].startswith("::error file=services/x/tests/integration/test_authz.py,title=Test failed%3A ")
    assert lines[0].endswith("::failure: AssertionError: assert None == 'http://localhost:5173'")
    assert "RuntimeError: login with *** failed" in lines[1]
    assert FAKE_PASSWORD not in proc.stdout


def test_cli_never_fails_the_caller(tmp_path):
    proc = run_cli(["junit", str(tmp_path / "missing.xml")], True)
    assert proc.returncode == 0
    bad = tmp_path / "bad.xml"
    bad.write_text("<not xml", encoding="utf-8")
    assert run_cli(["junit", str(bad)], True).returncode == 0


COMPOSE_LOGS = "\n".join(
    [
        'policy-service-1  | {"level": "INFO", "service": "policy", "msg": "request", "path": "/policies",'
        ' "status": 201}',
        'policy-service-1  | {"level": "WARNING", "service": "policy", "msg": "policy_create_conflict",'
        ' "quote_policy_exists": false, "policy_number_taken": true, "insured_name": "Asha Verma"}',
        'quote-service-1   | {"level": "WARNING", "service": "quote", "msg": "upstream_unreachable",'
        ' "target": "catalog", "path": "/internal/plans/3", "error": "ReadTimeout"}',
        'quote-service-1   | {"level": "WARNING", "service": "quote", "msg": "upstream_unreachable",'
        ' "target": "catalog", "path": "/internal/plans/3", "error": "ReadTimeout"}',
        'api-gateway-1     | {"level": "INFO", "service": "gateway", "msg": "request", "path": "/api/quotes",'
        ' "status": 502, "request_id": "abc"}',
        f'auth-service-1    | {{"level": "ERROR", "service": "auth", "msg": "login {FAKE_PASSWORD} failed"}}',
        "claims-service-1  | Traceback (most recent call last):",
        "claims-service-1  | not json, ignored",
    ]
)


def test_log_summary_counts_only_warnings_errors_and_5xx_with_allow_listed_fields():
    items = annotate.log_summary(COMPOSE_LOGS)
    text = " ".join(items)
    assert "quote: upstream_unreachable (target=catalog, path=/internal/plans/3, error=ReadTimeout) x2" in items
    assert "policy: policy_create_conflict (quote_policy_exists=False, policy_number_taken=True) x1" in items
    assert "gateway: 5xx (path=/api/quotes, status=502) x1" in items
    assert "claims-service-1: traceback x1" in items
    assert "status=201" not in text and "not json" not in text
    assert "Asha" not in text and "abc" not in text  # fields outside the allow-list never appear
    assert items.index("gateway: 5xx (path=/api/quotes, status=502) x1") < items.index(
        "quote: upstream_unreachable (target=catalog, path=/internal/plans/3, error=ReadTimeout) x2"
    )  # errors and 5xx first


def test_cli_logs_annotation_is_sanitized_and_bounded(env_file, tmp_path):
    logs = tmp_path / "logs.txt"
    logs.write_text(COMPOSE_LOGS + "\n" * 3, encoding="utf-8")
    proc = run_cli(["--env-file", str(env_file), "logs", str(logs)], True)
    lines = proc.stdout.strip().splitlines()
    assert proc.returncode == 0 and 1 <= len(lines) <= annotate.LOG_ANNOTATIONS
    assert all(x.startswith("::error title=Service warnings and errors during the live tests::") for x in lines)
    assert FAKE_PASSWORD not in proc.stdout and "*** failed" in proc.stdout
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    assert "no warnings, errors or 5xx" in run_cli(["--env-file", str(env_file), "logs", str(empty)], True).stdout


def test_live_assertion_messages_say_what_came_back_without_secrets():
    import httpx

    from tests.conftest import describe

    req = httpx.Request("POST", "http://gw/api/policies?token=x", headers={"Authorization": f"Bearer {FAKE_JWT}"})
    err = {"error": {"code": "CONFLICT", "message": "A policy for this quote already exists", "request_id": "r1"}}
    text = describe(httpx.Response(409, json=err, request=req))
    assert text == (
        "POST /api/policies -> HTTP 409 code=CONFLICT message=A policy for this quote already exists request_id=r1"
    )
    assert describe(httpx.Response(502, text="<html>bad gateway</html>", request=req)).endswith("(no error envelope)")
    ok = describe(httpx.Response(200, json={"id": 1, "insured_name": "Asha Verma"}, request=req))
    assert "Asha" not in ok and FAKE_JWT not in text and "token" not in text


def test_ci_scripts_use_the_sanitizer():
    live = (ROOT / "scripts/ci/live-tests.sh").read_text(encoding="utf-8")
    unit = (ROOT / "scripts/ci/unit-tests.sh").read_text(encoding="utf-8")
    lib = (ROOT / "scripts/deploy/lib.sh").read_text(encoding="utf-8")
    assert 'annotate error --title "Live Docker Compose tests"' in live
    assert "--junitxml" in live and 'annotate junit "$JUNIT"' in live
    assert 'annotate logs "$LOGS"' in live
    assert "--junitxml" in unit and "annotate.py" in unit and "--output-format" in unit
    assert 'GITHUB_ACTIONS:-}" == "true"' in lib and "annotate.py" in lib
    for text in (live, unit, lib):  # no raw, unsanitized error text from logs or .env
        assert "::error::$(" not in text and "cat .env" not in text


# ---------------------------------------------------------------- CORS (run 47819649150: test_cors_restricted)
def test_ci_gateway_allows_exactly_the_ci_frontend_origin():
    ci = yaml.safe_load((ROOT / "scripts/ci/docker-compose.ci.yml").read_text(encoding="utf-8"))
    origins = ci["services"]["api-gateway"]["environment"]["CORS_ORIGINS"].split(",")
    # the base stack's frontend origin, the same list as .env.example
    assert origins == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert "*" not in "".join(origins)
    authz = (ROOT / "tests/integration/test_authz.py").read_text(encoding="utf-8")
    assert '"Origin": "http://localhost:5173"' in authz and '"Origin": "http://evil.example"' in authz
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173" in example


def test_production_cors_is_unchanged():
    generate = (ROOT / "scripts/deploy/generate-env.sh").read_text(encoding="utf-8")
    assert 'echo "CORS_ORIGINS=$SCHEME://$DOMAIN"' in generate  # the site's own origin only
    prod = (ROOT / "scripts/deploy/docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "CORS_ORIGINS" not in prod.split("# Needs Docker Compose")[1]
    live = (ROOT / "scripts/ci/live-tests.sh").read_text(encoding="utf-8")
    assert "scripts/ci/docker-compose.ci.yml" in live and "docker-compose.prod.yml" not in live
