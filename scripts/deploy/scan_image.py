#!/usr/bin/env python3
"""Secret and sensitive-file scan of a Docker image, layer by layer (standard library only).

    docker save <image> > image.tar
    python3 scripts/deploy/scan_image.py image.tar [--env-file .env] [--name <image>]

Scans what `docker save` exports, so it sees everything that would be pushed, not only the final filesystem:
  * every layer tarball separately: a file added in one layer and deleted in a later one is still in the image
    (and on Docker Hub), so it is reported;
  * the image config: environment variables, labels, user;
  * the build history (`docker history --no-trunc`): ENV/ARG values and RUN build arguments.
Checks:
  * forbidden files: .env files, databases, private keys, credential files, git metadata, backups, uploaded documents;
  * secret-shaped content: private key blocks, cloud/registry tokens, JWTs;
  * the exact values of secrets from --env-file (e.g. the VM's .env) anywhere in config, history or layer content.
Findings in vendored/system paths (site-packages, node_modules, /usr, /etc) for generic patterns are warnings;
everything else, and any match of a real .env value, fails. Secret values are never printed.
Exit codes: 0 clean, 1 findings, 2 usage or unreadable archive.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tarfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

MAX_FILE_BYTES = 20 * 1024 * 1024
SECRET_NAME = re.compile(r"(PASS(WORD|WD)?|SECRET|TOKEN|PRIVATE|CREDENTIAL|API_?KEY|ACCESS_?KEY|_KEY)$|^KEY$", re.I)
# Variables that look secret by name but are public by design in the official base images.
SAFE_NAMES = {"GPG_KEY", "PYTHON_GPG_KEY", "NODE_GPG_KEY"}
# Values that are not secrets even under a secret-looking name.
TRIVIAL_VALUES = {"", "fake", "true", "false", "none", "null", "changeme", "dummy", "x"}

FORBIDDEN_FILES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(^|/)\.env(\.(?!example$|sample$|template$)[^/]+)?$"), "dotenv file"),
    (re.compile(r"\.(db|sqlite|sqlite3)$|\.db-(wal|shm|journal)$"), "database file"),
    (re.compile(r"(^|/)id_(rsa|dsa|ecdsa|ed25519)$"), "SSH private key"),
    (re.compile(r"\.(key|p12|pfx|jks|keystore)$"), "private key / keystore"),
    (re.compile(r"(^|/)\.docker/config\.json$"), "Docker registry credentials"),
    (re.compile(r"(^|/)\.(npmrc|pypirc|netrc|git-credentials)$"), "credential file"),
    (re.compile(r"(^|/)\.git(/|$)"), "git metadata"),
    (re.compile(r"(^|/)\.claude(/|$)"), "local tool settings"),
    (re.compile(r"(^|/)(backups|kyc-documents|claim-documents)(/|$)"), "backups / uploaded documents"),
    (re.compile(r"\.(dump|bak)$"), "database dump / backup"),
]
# Certificates (public) are normal in system and vendored paths; elsewhere they need a look.
CERT_FILE = re.compile(r"\.(pem|crt|cer)$")
VENDOR_PREFIXES = ("usr/", "etc/", "lib/", "var/lib/", "opt/yarn", "root/.npm/", "root/.cache/")
VENDOR_PARTS = ("/site-packages/", "/dist-packages/", "/node_modules/")

CONTENT_PATTERNS: list[tuple[re.Pattern[bytes], str]] = [
    (re.compile(rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----"), "private key"),
    (re.compile(rb"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
    (re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{36}\b"), "GitHub token"),
    (re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{50,}"), "GitHub fine-grained token"),
    (re.compile(rb"\bdckr_pat_[A-Za-z0-9_-]{20,}"), "Docker Hub access token"),
    (re.compile(rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}"), "API secret key (sk-...)"),
    (re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(rb"AccountKey=[A-Za-z0-9+/]{40,}={0,2}"), "Azure storage account key"),
    (re.compile(rb"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "JSON Web Token"),
]


@dataclass
class Report:
    image: str
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    layers: int = 0
    files: int = 0
    skipped_large: int = 0

    def fail(self, msg: str) -> None:
        if msg not in self.failures:
            self.failures.append(msg)

    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)


def load_env_secrets(path: str | None) -> dict[str, bytes]:
    """Secret values from an env file: secret-looking names with a non-trivial value of 8+ characters."""
    if not path:
        return {}
    secrets: dict[str, bytes] = {}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name = name.strip().removeprefix("export ").strip()
            value = value.split(" #", 1)[0].strip().strip("'\"")
            if SECRET_NAME.search(name) and name not in SAFE_NAMES and len(value) >= 8:
                if value.lower() not in TRIVIAL_VALUES:
                    secrets[name] = value.encode()
    return secrets


def is_vendor(path: str) -> bool:
    p = path.lstrip("./")
    return p.startswith(VENDOR_PREFIXES) or any(part in "/" + p for part in VENDOR_PARTS)


def check_assignments(text: str, where: str, env_secrets: dict[str, bytes], report: Report) -> None:
    """NAME=value pairs (ENV, ARG defaults, RUN |n build args, config Env): secret names must not carry values."""
    for name, value in re.findall(r"(?:^|[\s|])([A-Za-z_][A-Za-z0-9_]*)=(\"[^\"]*\"|'[^']*'|\S*)", text):
        value = value.strip("'\"")
        if SECRET_NAME.search(name) and name not in SAFE_NAMES and value.lower() not in TRIVIAL_VALUES:
            if not value.startswith("$"):  # "$VAR" references are not values
                report.fail(f"{where}: {name} has a value baked into the image")
    check_text(text.encode(), where, env_secrets, report, vendor=False)


def check_text(data: bytes, where: str, env_secrets: dict[str, bytes], report: Report, vendor: bool) -> None:
    for name, value in env_secrets.items():
        if value in data:
            report.fail(f"{where}: contains the value of {name} from the env file")
    for pattern, label in CONTENT_PATTERNS:
        if pattern.search(data):
            (report.warn if vendor else report.fail)(f"{where}: looks like a {label}")


def history_for_layers(config: dict, layer_count: int) -> list[str]:
    """created_by of the history entry that produced each layer (empty_layer entries add no layer)."""
    producing = [h.get("created_by", "") for h in config.get("history", []) if not h.get("empty_layer")]
    if len(producing) != layer_count:
        return [""] * layer_count
    return producing


def short(cmd: str, limit: int = 90) -> str:
    cmd = re.sub(r"\s+", " ", cmd.replace("/bin/sh -c #(nop) ", "").replace("/bin/sh -c ", "RUN ")).strip()
    return cmd if len(cmd) <= limit else cmd[: limit - 3] + "..."


def scan_layer(layer: tarfile.TarFile, label: str, env_secrets: dict[str, bytes], report: Report) -> None:
    for member in layer:
        path = member.name.lstrip("./")
        if not path:
            continue
        base = PurePosixPath(path).name
        if base.startswith(".wh."):  # whiteout: deletes a file of a lower layer (that layer is scanned itself)
            continue
        report.files += 1
        vendor = is_vendor(path)
        for pattern, what in FORBIDDEN_FILES:
            if pattern.search(path):
                if not vendor:
                    report.fail(f"{label}: {what}: /{path}")
                else:
                    report.warn(f"{label}: {what} in a vendored/system path: /{path}")
        if CERT_FILE.search(path) and not vendor:
            report.warn(f"{label}: certificate file outside system paths (check it is public): /{path}")
        if not member.isfile():
            continue
        if member.size > MAX_FILE_BYTES:
            report.skipped_large += 1
            continue
        fh = layer.extractfile(member)
        if fh is None:
            continue
        check_text(fh.read(), f"{label}: /{path}", env_secrets, report, vendor)


def scan_archive(archive: str, env_secrets: dict[str, bytes], name: str = "") -> Report:
    report = Report(image=name or archive)
    with tarfile.open(archive, "r:*") as outer:
        manifest = json.load(outer.extractfile("manifest.json"))
        if not manifest:
            raise ValueError("empty manifest.json")
        entry = manifest[0]
        report.image = name or ", ".join(entry.get("RepoTags") or []) or archive
        config = json.load(outer.extractfile(entry["Config"]))
        layers = entry["Layers"]
        report.layers = len(layers)

        # --- image config: what every container starts with
        cfg = config.get("config") or {}
        for item in cfg.get("Env") or []:
            check_assignments(item, "config Env", env_secrets, report)
        for key, value in (cfg.get("Labels") or {}).items():
            name = re.sub(r"[^A-Za-z0-9_]", "_", key)  # org.example.api-token -> org_example_api_token
            check_assignments(f"{name}={value}", f"config Label {key}", env_secrets, report)
        user = (cfg.get("User") or "").split(":")[0]
        if user in ("", "root", "0"):
            report.warn("config: the image runs as root (no USER instruction)")

        # --- build history: ENV/ARG/RUN lines as recorded by the builder
        for i, h in enumerate(config.get("history", []), 1):
            created_by = h.get("created_by", "")
            check_assignments(created_by, f"history step {i} ({short(created_by, 60)})", env_secrets, report)

        # --- every layer on its own (deleted files still ship in the lower layer)
        produced_by = history_for_layers(config, len(layers))
        for idx, layer_path in enumerate(layers):
            label = f"layer {idx + 1}/{len(layers)}"
            if produced_by[idx]:
                label += f" [{short(produced_by[idx], 60)}]"
            # streamed, so a large layer is never held in memory at once (gzip/uncompressed both handled)
            with tarfile.open(fileobj=outer.extractfile(layer_path), mode="r|*") as layer:
                scan_layer(layer, label, env_secrets, report)
    return report


def print_report(report: Report) -> None:
    status = "FAIL" if report.failures else "ok"
    print(f"[{status}] {report.image}: {report.layers} layers, {report.files} files", end="")
    large = report.skipped_large
    print(f", {large} files over {MAX_FILE_BYTES // 2**20} MB not content-scanned" if large else "")
    for msg in report.failures:
        print(f"  FAIL  {msg}")
    for msg in report.warnings:
        print(f"  warn  {msg}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("archive", help="output of `docker save <image>`")
    ap.add_argument("--env-file", help="env file whose secret values must not appear in the image (e.g. .env)")
    ap.add_argument("--name", default="", help="image name for the report")
    args = ap.parse_args(argv)
    try:
        report = scan_archive(args.archive, load_env_secrets(args.env_file), args.name)
    except (OSError, KeyError, ValueError, tarfile.TarError, json.JSONDecodeError) as exc:
        print(f"[ERROR] cannot scan {args.name or args.archive}: {exc}", file=sys.stderr)
        return 2
    print_report(report)
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
