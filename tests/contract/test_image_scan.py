"""scripts/deploy/scan_image.py on synthetic `docker save` archives (no Docker engine needed).

Proves the scan covers every layer (including files deleted by a later layer), the image config and the build
history, not only the final filesystem. All secret values below are fake test strings.
"""

import gzip
import importlib.util
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("scan_image", ROOT / "scripts/deploy/scan_image.py")
scan_image = importlib.util.module_from_spec(_spec)
sys.modules["scan_image"] = scan_image  # dataclasses need the module registered
_spec.loader.exec_module(scan_image)

FAKE_JWT_SECRET = "test-only-jwt-secret-not-real-0123456789"
FAKE_DB_PASSWORD = "TestOnlyDbPassw0rd-fake"


def _tar_bytes(files: dict[str, bytes], gzipped: bool = False) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    return gzip.compress(raw) if gzipped else raw


def make_image(
    tmp_path: Path,
    layers: list[dict[str, bytes]],
    history: list[str] | None = None,
    env: list[str] | None = None,
    labels: dict | None = None,
    user: str = "appuser",
    gzipped: bool = False,
    oci: bool = True,
) -> str:
    """Write an archive shaped like `docker save` output (OCI blobs/ layout by default)."""
    history = history or [f"COPY layer{i} /app" for i in range(len(layers))]
    config = {
        "config": {"Env": env or ["PATH=/usr/local/bin:/usr/bin", "GPG_KEY=A035C8C19219BA821ECEA86B64E628F8D684696D"],
                   "Labels": labels or {}, "User": user},
        "history": [{"created_by": h} for h in history],
    }  # fmt: skip
    entries: dict[str, bytes] = {}
    layer_paths = []
    for i, files in enumerate(layers):
        path = f"blobs/sha256/layer{i}" if oci else f"layer{i}/layer.tar"
        entries[path] = _tar_bytes(files, gzipped)
        layer_paths.append(path)
    entries["blobs/sha256/config"] = json.dumps(config).encode()
    entries["manifest.json"] = json.dumps(
        [{"Config": "blobs/sha256/config", "RepoTags": ["example/coverwise:test"], "Layers": layer_paths}]
    ).encode()
    archive = tmp_path / "image.tar"
    archive.write_bytes(_tar_bytes(entries))
    return str(archive)


@pytest.fixture()
def env_file(tmp_path):
    p = tmp_path / ".env"
    p.write_text(
        f"# test env\nJWT_SECRET={FAKE_JWT_SECRET}\nAUTH_DB_PASSWORD={FAKE_DB_PASSWORD}\n"
        "AI_PROVIDER=fake\nJWT_EXPIRE_MINUTES=60\nADMIN_EMAIL=admin@coverwise.test\n",
        encoding="utf-8",
    )
    return str(p)


def scan(archive, env_file=None):
    return scan_image.scan_archive(archive, scan_image.load_env_secrets(env_file))


def test_env_file_parsing_keeps_only_secrets(env_file):
    secrets = scan_image.load_env_secrets(env_file)
    assert set(secrets) == {"JWT_SECRET", "AUTH_DB_PASSWORD"}


def test_clean_image_passes(tmp_path, env_file):
    archive = make_image(tmp_path, [
        {"usr/local/bin/python3": b"\x7fELF...", "etc/ssl/certs/ca.pem": b"-----BEGIN CERTIFICATE-----"},
        {"app/service/app/main.py": b"from fastapi import FastAPI\napp = FastAPI()\n", "app/.env.example": b"X="},
    ])  # fmt: skip
    report = scan(archive, env_file)
    assert report.failures == []
    assert report.layers == 2 and report.files == 4


def test_file_deleted_in_later_layer_is_still_found(tmp_path):
    # Layer 1 adds a .env, layer 2 deletes it (whiteout): the final filesystem is clean, the image is not.
    archive = make_image(tmp_path, [{"app/.env": b"JWT_SECRET=whatever"}, {"app/.wh..env": b""}])
    report = scan(archive)
    assert any("dotenv file: /app/.env" in f and "layer 1/2" in f for f in report.failures)


@pytest.mark.parametrize(
    "path",
    ["app/data/auth.db", "root/.ssh/id_ed25519", "app/.git/config", "root/.docker/config.json",
     "app/backups/20261207/auth.dump", "app/data/kyc-documents/1/pan.enc", "app/.env.production"],
)  # fmt: skip
def test_forbidden_files_fail(tmp_path, path):
    report = scan(make_image(tmp_path, [{path: b"x"}]))
    assert report.failures, path


def test_env_secret_value_in_layer_content_fails_without_printing_it(tmp_path, env_file):
    archive = make_image(tmp_path, [{"app/service/app/settings.py": f'KEY = "{FAKE_JWT_SECRET}"'.encode()}])
    report = scan(archive, env_file)
    assert any("value of JWT_SECRET" in f for f in report.failures)
    assert not any(FAKE_JWT_SECRET in f for f in report.failures + report.warnings)


def test_secret_in_build_history_fails(tmp_path, env_file):
    history = ["COPY base /", f"RUN |1 DB_PASSWORD={FAKE_DB_PASSWORD} /bin/sh -c pip install -r requirements.txt"]
    report = scan(make_image(tmp_path, [{"a": b"1"}, {"b": b"2"}], history=history), env_file)
    assert any("history step 2" in f and "DB_PASSWORD has a value" in f for f in report.failures)
    assert any("value of AUTH_DB_PASSWORD" in f for f in report.failures)


def test_arg_and_env_defaults_in_history_fail(tmp_path):
    history = ["ARG API_KEY=abc123def456", "ENV INTERNAL_SERVICE_TOKEN=hardcoded-token-value"]
    report = scan(make_image(tmp_path, [{"a": b"1"}], history=["COPY a /"] + history))
    assert sum("has a value baked into the image" in f for f in report.failures) == 2


def test_config_env_and_labels_checked(tmp_path, env_file):
    env = ["PATH=/usr/bin", f"JWT_SECRET={FAKE_JWT_SECRET}", "GPG_KEY=A035C8C19219BA821ECEA86B64E628F8D684696D"]
    report = scan(make_image(tmp_path, [{"a": b"1"}], env=env, labels={"build.token": "abcdef123456"}), env_file)
    assert any("config Env: JWT_SECRET" in f for f in report.failures)
    assert any("config Label" in f for f in report.failures)
    assert not any("GPG_KEY" in f for f in report.failures)  # public by design in the python base image


def test_private_key_fails_in_app_but_warns_in_vendor_paths(tmp_path):
    key = b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----\nAAAA\n"  # stub, assembled so repo scanners don't flag it
    archive = make_image(tmp_path, [{
        "app/service/app/deploy_key.txt": key,
        "usr/local/lib/python3.12/site-packages/somepkg/tests/key.txt": key,
    }])  # fmt: skip
    report = scan(archive)
    assert any("/app/service/app/deploy_key.txt" in f for f in report.failures)
    assert any("site-packages" in w for w in report.warnings)
    assert not any("site-packages" in f for f in report.failures)


def test_tokens_detected(tmp_path):
    token = b"dckr_pat_" + b"A" * 27
    report = scan(make_image(tmp_path, [{"app/dist/assets/index.js": b"const t='" + token + b"';"}]))
    assert any("Docker Hub access token" in f for f in report.failures)


def test_gzip_layers_and_legacy_layout(tmp_path):
    archive = make_image(tmp_path, [{"app/.env": b"x"}], gzipped=True, oci=False)
    assert any("dotenv file" in f for f in scan(archive).failures)


def test_root_user_is_a_warning(tmp_path):
    report = scan(make_image(tmp_path, [{"a": b"1"}], user=""))
    assert report.failures == []
    assert any("runs as root" in w for w in report.warnings)


def test_cli_exit_codes(tmp_path, env_file, capsys):
    clean = make_image(tmp_path, [{"app/main.py": b"print(1)"}])
    assert scan_image.main([clean, "--env-file", env_file, "--name", "clean"]) == 0
    dirty = tmp_path / "d"
    dirty.mkdir()
    assert scan_image.main([make_image(dirty, [{"app/.env": b"x"}])]) == 1
    assert scan_image.main([str(tmp_path / "missing.tar")]) == 2
    out = capsys.readouterr().out
    assert "[ok] clean" in out and "[FAIL]" in out
