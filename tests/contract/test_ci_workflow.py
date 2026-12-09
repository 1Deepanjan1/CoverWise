"""Static checks of the GitHub Actions workflow (.github/workflows/ci-cd.yml): nothing is published unless every test,
the image scan and the live Compose tests passed on main with CI_PUBLISH=true; secrets stay in one step; the
public repository's logs and permissions are locked down; nothing deploys to Azure."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_TEXT = (ROOT / ".github/workflows/ci-cd.yml").read_text(encoding="utf-8")
WORKFLOW = yaml.safe_load(WORKFLOW_TEXT)
TRIGGERS = WORKFLOW.get("on", WORKFLOW.get(True))  # YAML 1.1 reads the key `on` as True
JOBS = WORKFLOW["jobs"]
IMAGE_STEPS = JOBS["images"]["steps"]


def step(name_part: str) -> dict:
    matches = [s for s in IMAGE_STEPS if name_part in s.get("name", "")]
    assert len(matches) == 1, name_part
    return matches[0]


def index(name_part: str) -> int:
    return IMAGE_STEPS.index(step(name_part))


def all_steps():
    for job in JOBS.values():
        yield from job["steps"]


def test_triggers_are_push_to_main_and_manual_only():
    assert set(TRIGGERS) == {"push", "workflow_dispatch"}
    assert TRIGGERS["push"]["branches"] == ["main"]
    assert "pull_request_target" not in WORKFLOW_TEXT and "pull_request" not in TRIGGERS


def test_read_only_token_everywhere():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert all("permissions" not in job for job in JOBS.values())


def test_actions_are_pinned_to_full_commit_shas():
    uses = [s["uses"] for s in all_steps() if "uses" in s]
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref
        assert ref.split("/")[0] == "actions", f"only GitHub's own actions are used: {ref}"


def test_checkout_does_not_keep_the_token():
    for s in all_steps():
        if s.get("uses", "").startswith("actions/checkout@"):
            assert s["with"]["persist-credentials"] is False


def test_images_job_needs_the_unit_tests():
    assert JOBS["images"]["needs"] == "test"
    assert "unit-tests.sh" in str(JOBS["test"]["steps"])


def test_build_scan_and_live_tests_come_before_publishing():
    build = index("Build all 14 images")
    live = index("Live Docker Compose tests")
    publish = index("Publish to Docker Hub")
    assert build < live < publish
    assert "publish-images.sh --dry-run" in step("Build all 14 images")["run"]
    assert "scripts/ci/live-tests.sh" in step("Live Docker Compose tests")["run"]


def test_publish_is_gated_on_main_and_ci_publish_true():
    assert JOBS["images"]["env"]["PUBLISH"] == "${{ github.ref == 'refs/heads/main' && vars.CI_PUBLISH == 'true' }}"
    pub = step("Publish to Docker Hub")
    assert pub["if"] == "env.PUBLISH == 'true'"  # implicit success(): never after a failed test or scan
    assert "always()" not in pub["if"] and "failure()" not in pub["if"] and "continue-on-error" not in pub
    run = pub["run"]
    assert "publish-images.sh --no-build --confirm-private" in run  # re-checks tags, re-scans, then pushes
    assert "--dry-run" not in run


def test_no_step_can_skip_failures_or_push_directly():
    for s in all_steps():
        assert "continue-on-error" not in s, s.get("name")
        run = s.get("run", "")
        assert "docker push" not in run and "docker buildx" not in run, s.get("name")
        assert "|| true" not in run or "logout" in s.get("name", ""), s.get("name")


def test_secrets_are_used_only_in_the_login_step():
    users = [s.get("name") for s in all_steps() if "secrets." in str(s)]
    assert users == ["Docker Hub login (main only)"]
    login = step("Docker Hub login")
    assert "--password-stdin" in login["run"] and "printf '%s' \"$DOCKERHUB_TOKEN\"" in login["run"]
    assert login["if"] == "env.ON_MAIN == 'true'"
    assert "secrets." not in str(JOBS["test"])


def test_logout_and_env_removal_always_run():
    last = IMAGE_STEPS[-1]
    assert last["if"] == "always()"
    assert "docker logout" in last["run"] and "rm -f .env" in last["run"]


def test_commit_tags_and_one_private_repository():
    assert "IMAGE_TAG=${GITHUB_SHA::7}" in step("Image tag")["run"]
    assert WORKFLOW["env"]["DOCKERHUB_REPO"] == "${{ vars.DOCKERHUB_REPO || '1deepanjan1/coverwise' }}"
    assert "latest" not in WORKFLOW_TEXT


def test_fake_ai_provider_and_masked_generated_secrets():
    env_step = step("Throwaway .env")["run"]
    assert "generate-env.sh --domain localhost --with-ai" in env_step
    assert "grep -qx 'AI_PROVIDER=fake' .env" in env_step
    assert "::add-mask::" in env_step
    live = (ROOT / "scripts/ci/live-tests.sh").read_text(encoding="utf-8")
    assert "grep -qx 'AI_PROVIDER=fake' .env" in live


def test_no_artifacts_and_no_deployment():
    text = WORKFLOW_TEXT.lower()
    for word in ("upload-artifact", "deploy.sh", "push-to-vm", "ssh ", "azure/login", "az vm"):
        assert word not in text, word


def test_live_tests_never_touch_the_production_project():
    live = (ROOT / "scripts/ci/live-tests.sh").read_text(encoding="utf-8")
    assert 'PROJECT="${CI_PROJECT:-coverwise-ci}"' in live
    assert '[[ "$PROJECT" != "coverwise"' in live
    assert "--pull never" in live and "--no-build" in live
    assert "docker-compose.prod.yml" not in live


def test_unit_job_installs_tesseract_like_the_images():
    # claims and KYC unit tests read documents with Tesseract (first CI run failed without it)
    steps = JOBS["test"]["steps"]
    names = [s.get("name", "") for s in steps]
    ocr = next(i for i, n in enumerate(names) if n.startswith("Tesseract OCR"))
    tests = next(i for i, s in enumerate(steps) if "unit-tests.sh" in s.get("run", ""))
    assert ocr < tests
    assert "tesseract-ocr tesseract-ocr-eng" in steps[ocr]["run"]
    for service in ("claims-service", "customer-service"):
        dockerfile = (ROOT / f"services/{service}/Dockerfile").read_text(encoding="utf-8")
        assert "tesseract-ocr tesseract-ocr-eng" in dockerfile, service
