"""Functional tests of scripts/deploy/publish-images.sh with a fake `docker` and `curl` (no Docker, no network):
published tags are never overwritten, an inconclusive registry answer stops the publish, a public repository is
refused, and --no-build still scans before pushing."""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REPO = "exampleuser/coverwise"
TAG = "abc1234"
IMAGES = 14


def find_bash() -> str | None:
    if os.name == "nt":  # Git for Windows; System32\bash.exe is WSL and may not be installed
        for candidate in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
            if Path(candidate).exists():
                return candidate
        return None
    return shutil.which("bash")


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not available")


def _tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def clean_image_archive() -> bytes:
    config = {"config": {"Env": ["PATH=/usr/bin"], "User": "appuser"}, "history": [{"created_by": "COPY app /app"}]}
    return _tar({
        "blobs/sha256/l0": _tar({"app/main.py": b"print(1)"}),
        "blobs/sha256/c": json.dumps(config).encode(),
        "manifest.json": json.dumps([{"Config": "blobs/sha256/c", "Layers": ["blobs/sha256/l0"]}]).encode(),
    })  # fmt: skip


FAKE_DOCKER = r"""#!/usr/bin/env bash
S="$(dirname "$0")/../state"
echo "docker $*" >> "$S/docker.log"
case "$*" in
  info*) exit 0 ;;
  "manifest inspect "*)
    mode="$(cat "$S/manifest" 2>/dev/null || echo absent)"
    case "$mode" in
      exists) echo '{"schemaVersion":2}'; exit 0 ;;
      absent) echo "no such manifest: docker.io/$3" >&2; exit 1 ;;
      some-exist)
        if [[ "$3" == *frontend-ai-* ]]; then echo '{}'; exit 0; fi
        echo "no such manifest: $3" >&2; exit 1 ;;
      denied) echo "errors: denied: requested access to the resource is denied" >&2; exit 1 ;;
      *) echo "Get https://registry-1.docker.io/v2/: net/http: TLS handshake timeout" >&2; exit 1 ;;
    esac ;;
  "image inspect --format"*) echo "exampleuser/coverwise@sha256:0123"; exit 0 ;;
  "image inspect "*) [[ -f "$S/missing_image" ]] && exit 1; exit 0 ;;
  "save "*) cat "$S/image.tar"; exit 0 ;;
  "push "*) exit 0 ;;
  *) exit 0 ;;
esac
"""

FAKE_CURL = r"""#!/usr/bin/env bash
S="$(dirname "$0")/../state"
echo "curl $*" >> "$S/curl.log"
printf '%s' "$(cat "$S/hub_code" 2>/dev/null || echo 404)"
"""


@pytest.fixture()
def sandbox(tmp_path):
    app, bin_dir, state = tmp_path / "app", tmp_path / "bin", tmp_path / "state"
    (app / "scripts").mkdir(parents=True)
    bin_dir.mkdir()
    state.mkdir()
    (tmp_path / "tmp").mkdir()
    shutil.copytree(ROOT / "scripts/deploy", app / "scripts/deploy")
    (app / ".env").write_text("JWT_SECRET=test-only-value-0123456789abcdef\nAI_PROVIDER=fake\n", encoding="utf-8")
    (state / "image.tar").write_bytes(clean_image_archive())
    py = Path(sys.executable).as_posix()
    shim = f'#!/usr/bin/env bash\nexec "{py}" "$@"\n'
    for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL), ("python3", shim)):
        (bin_dir / name).write_bytes(body.encode())  # LF line endings on every OS
    return tmp_path


def publish(sandbox: Path, *args: str, manifest: str = "absent", hub_code: str = "404") -> tuple[int, str]:
    (sandbox / "state/manifest").write_text(manifest, encoding="utf-8")
    (sandbox / "state/hub_code").write_text(hub_code, encoding="utf-8")
    for log in ("docker.log", "curl.log"):
        (sandbox / "state" / log).write_text("", encoding="utf-8")
    script = (
        'cd "$(dirname "$0")/app" && chmod +x ../bin/* && export PATH="$(cd ../bin && pwd):$PATH" '
        'TMPDIR="$(cd ../tmp && pwd)" && exec bash scripts/deploy/publish-images.sh "$@"'
    )
    (sandbox / "run.sh").write_bytes(script.encode())
    proc = subprocess.run(  # noqa: S603 - fixed local test harness
        [BASH, str(sandbox / "run.sh"), "--tag", TAG, "--repo", REPO, *args],
        capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    return proc.returncode, proc.stdout + proc.stderr


def docker_calls(sandbox: Path, prefix: str) -> list[str]:
    log = (sandbox / "state/docker.log").read_text(encoding="utf-8").splitlines()
    return [line for line in log if line.startswith(f"docker {prefix}")]


def test_preflight_checks_registry_only(sandbox):
    rc, out = publish(sandbox, "--preflight", "--confirm-private")
    assert rc == 0, out
    assert "Preflight passed" in out and f"all {IMAGES} tags are new" in out
    assert len(docker_calls(sandbox, "manifest inspect")) == IMAGES
    for call in ("compose", "push", "save"):
        assert not docker_calls(sandbox, call), call


def test_no_build_scans_then_pushes_all_images(sandbox):
    rc, out = publish(sandbox, "--no-build", "--confirm-private")
    assert rc == 0, out
    assert not docker_calls(sandbox, "compose"), "--no-build must not build"
    assert len(docker_calls(sandbox, "save")) == IMAGES, "every image is scanned before any push"
    pushes = docker_calls(sandbox, "push")
    assert len(pushes) == IMAGES
    assert {p.split()[-1] for p in pushes} >= {f"{REPO}:auth-service-{TAG}", f"{REPO}:frontend-ai-{TAG}"}
    log = (sandbox / "state/docker.log").read_text(encoding="utf-8")
    assert log.index("save ") < log.index("manifest inspect") < log.index("push ")


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        ("exists", "already exist on Docker Hub and are never overwritten"),
        ("some-exist", "already exist on Docker Hub and are never overwritten"),
        ("denied", "registry check inconclusive"),
        ("network", "registry check inconclusive"),
    ],
)
def test_existing_or_unverifiable_tags_stop_the_publish(sandbox, manifest, message):
    rc, out = publish(sandbox, "--no-build", "--confirm-private", manifest=manifest)
    assert rc != 0
    assert message in out and "nothing was pushed" in out
    assert not docker_calls(sandbox, "push")


@pytest.mark.parametrize("manifest", ["exists", "denied"])
def test_preflight_fails_the_same_way(sandbox, manifest):
    rc, out = publish(sandbox, "--preflight", "--confirm-private", manifest=manifest)
    assert rc != 0 and "nothing was pushed" in out


@pytest.mark.parametrize(
    ("hub_code", "args", "message"),
    [
        ("200", ["--confirm-private"], "is PUBLIC on Docker Hub"),
        ("404", [], "re-run with --confirm-private"),
        ("000", ["--confirm-private"], "could not check the repository visibility"),
        ("500", ["--confirm-private"], "could not check the repository visibility"),
    ],
)
def test_public_or_unknown_visibility_stops_the_publish(sandbox, hub_code, args, message):
    rc, out = publish(sandbox, "--no-build", *args, hub_code=hub_code)
    assert rc != 0 and message in out
    assert not docker_calls(sandbox, "push") and not docker_calls(sandbox, "manifest")


def test_no_build_requires_the_images(sandbox):
    (sandbox / "state/missing_image").write_text("1", encoding="utf-8")
    rc, out = publish(sandbox, "--no-build", "--confirm-private")
    assert rc != 0 and "expected image was not built" in out
    assert not docker_calls(sandbox, "push")


def test_dry_run_never_contacts_the_registry(sandbox):
    rc, out = publish(sandbox, "--dry-run")
    assert rc == 0, out
    assert "Dry run: nothing was pushed." in out
    assert len(docker_calls(sandbox, "compose")) == 3  # backend, core frontend, AI frontend
    assert not docker_calls(sandbox, "manifest") and not docker_calls(sandbox, "push")
    assert not (sandbox / "state/curl.log").read_text(encoding="utf-8")
