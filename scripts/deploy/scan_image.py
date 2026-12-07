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
  * Directory entries: empty volume mount points (/data/kyc-documents, /data/claim-documents) and Debian's
    /var/backups are expected; only the files inside them are reported.
  * Every regular file is content-scanned; files over 20 MB are read in overlapping chunks, never skipped.
  * Reviewed, exactly-pinned dependency findings (KNOWN_VENDOR_FINDINGS) are listed as "known" instead of
    "warn"; they never hide a .env value match, a failure, or the same pattern anywhere else.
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

MAX_FILE_BYTES = 20 * 1024 * 1024  # files larger than this are content-scanned in chunks
CHUNK_BYTES = 8 * 1024 * 1024
MIN_OVERLAP = 4096  # bytes carried between chunks, so a match across a chunk boundary is not missed
SECRET_NAME = re.compile(r"(PASS(WORD|WD)?|SECRET|TOKEN|PRIVATE|CREDENTIAL|API_?KEY|ACCESS_?KEY|_KEY)$|^KEY$", re.I)
# Variables that look secret by name but are public by design in the official base images.
SAFE_NAMES = {"GPG_KEY", "PYTHON_GPG_KEY", "NODE_GPG_KEY"}
# Values that are not secrets even under a secret-looking name.
TRIVIAL_VALUES = {"", "fake", "true", "false", "none", "null", "changeme", "dummy", "x"}

# (pattern, what, directory entry allowed). "Directory allowed" rules match data locations, not data: an empty
# directory there is fine (volume mount point, Debian's /var/backups), every file inside it is still reported.
FORBIDDEN_FILES: list[tuple[re.Pattern[str], str, bool]] = [
    (re.compile(r"(^|/)\.env(\.(?!example$|sample$|template$)[^/]+)?$"), "dotenv file", False),
    (re.compile(r"\.(db|sqlite|sqlite3)$|\.db-(wal|shm|journal)$"), "database file", False),
    (re.compile(r"(^|/)id_(rsa|dsa|ecdsa|ed25519)$"), "SSH private key", False),
    (re.compile(r"\.(key|p12|pfx|jks|keystore)$"), "private key / keystore", False),
    (re.compile(r"(^|/)\.docker/config\.json$"), "Docker registry credentials", False),
    (re.compile(r"(^|/)\.(npmrc|pypirc|netrc|git-credentials)$"), "credential file", False),
    (re.compile(r"(^|/)\.git(/|$)"), "git metadata", False),
    (re.compile(r"(^|/)\.claude(/|$)"), "local tool settings", False),
    (
        re.compile(r"(^|/)(backups|kyc-documents|claim-documents)(/|$)|^data/(blobs|ai-usage)(/|$)"),
        "backups / uploaded documents",
        True,
    ),
    (re.compile(r"\.(dump|bak)$"), "database dump / backup", False),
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

# Dependency findings reviewed by hand (2026-12-07). Each entry is pinned to one vendored file and one pattern:
# the same pattern in any other file, any .env value match and anything outside vendored paths are unaffected.
KNOWN_VENDOR_FINDINGS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"/site-packages/cryptography/hazmat/primitives/serialization/"
                   r"(ssh\.py|__pycache__/ssh\.cpython-\d+\.pyc)$"),
        "private key",
        "cryptography: OpenSSH key-format marker constant (_SK_START), no key material",
    ),
    (
        re.compile(r"/site-packages/PyJWT-[0-9.]+\.dist-info/METADATA$"),
        "JSON Web Token",
        "PyJWT: README example token (payload {\"some\": \"payload\"})",
    ),
]  # fmt: skip


@dataclass
class Report:
    image: str
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    layers: int = 0
    files: int = 0
    large_files: int = 0  # over MAX_FILE_BYTES, content-scanned in chunks
    known: list[str] = field(default_factory=list)

    def fail(self, msg: str) -> None:
        if msg not in self.failures:
            self.failures.append(msg)

    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)

    def note_known(self, msg: str) -> None:
        if msg not in self.known:
            self.known.append(msg)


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


def normalise(name: str) -> str:
    """Layer member name -> path without "./" or "/" prefix. Keeps a leading dot (".env", ".git")."""
    while name.startswith("./"):
        name = name[2:]
    return name.lstrip("/").rstrip("/")


def is_vendor(path: str) -> bool:
    p = normalise(path)
    return p.startswith(VENDOR_PREFIXES) or any(part in "/" + p for part in VENDOR_PARTS)


def known_vendor_finding(path: str, label: str) -> str | None:
    for pattern, known_label, reason in KNOWN_VENDOR_FINDINGS:
        if known_label == label and pattern.search("/" + normalise(path)):
            return reason
    return None


def check_assignments(text: str, where: str, env_secrets: dict[str, bytes], report: Report) -> None:
    """NAME=value pairs (ENV, ARG defaults, RUN |n build args, config Env): secret names must not carry values."""
    for name, value in re.findall(r"(?:^|[\s|])([A-Za-z_][A-Za-z0-9_]*)=(\"[^\"]*\"|'[^']*'|\S*)", text):
        value = value.strip("'\"")
        if SECRET_NAME.search(name) and name not in SAFE_NAMES and value.lower() not in TRIVIAL_VALUES:
            if not value.startswith("$"):  # "$VAR" references are not values
                report.fail(f"{where}: {name} has a value baked into the image")
    check_text(text.encode(), where, env_secrets, report, vendor=False)


def check_text(
    data: bytes, where: str, env_secrets: dict[str, bytes], report: Report, vendor: bool, path: str = ""
) -> None:
    for name, value in env_secrets.items():
        if value in data:
            report.fail(f"{where}: contains the value of {name} from the env file")
    for pattern, label in CONTENT_PATTERNS:
        if pattern.search(data):
            msg = f"{where}: looks like a {label}"
            if not vendor:
                report.fail(msg)
            elif reason := known_vendor_finding(path, label):
                report.note_known(f"{msg} ({reason})")
            else:
                report.warn(msg)


def check_stream(fh, where: str, env_secrets: dict[str, bytes], report: Report, vendor: bool, path: str) -> None:
    """Content-scan a file of any size in overlapping chunks (memory stays bounded, nothing is skipped)."""
    overlap = max([MIN_OVERLAP] + [len(v) for v in env_secrets.values()])
    tail = b""
    while chunk := fh.read(CHUNK_BYTES):
        window = tail + chunk
        check_text(window, where, env_secrets, report, vendor, path)
        tail = window[-overlap:]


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
        path = normalise(member.name)
        if not path:
            continue
        base = PurePosixPath(path).name
        if base.startswith(".wh."):  # whiteout: deletes a file of a lower layer (that layer is scanned itself)
            continue
        report.files += 1
        vendor = is_vendor(path)
        for pattern, what, dir_allowed in FORBIDDEN_FILES:
            if member.isdir() and dir_allowed:
                continue  # an empty data location (mount point, /var/backups); files inside are still checked
            if pattern.search(path):
                if not vendor:
                    report.fail(f"{label}: {what}: /{path}" + (" (directory)" if member.isdir() else ""))
                else:
                    report.warn(f"{label}: {what} in a vendored/system path: /{path}")
        if CERT_FILE.search(path) and not vendor:
            report.warn(f"{label}: certificate file outside system paths (check it is public): /{path}")
        if not member.isfile():
            continue
        fh = layer.extractfile(member)
        if fh is None:
            continue
        if member.size > MAX_FILE_BYTES:
            report.large_files += 1
            check_stream(fh, f"{label}: /{path}", env_secrets, report, vendor, path)
        else:
            check_text(fh.read(), f"{label}: /{path}", env_secrets, report, vendor, path)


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


def print_report(report: Report, verbose: bool = False) -> None:
    status = "FAIL" if report.failures else "ok"
    print(f"[{status}] {report.image}: {report.layers} layers, {report.files} files", end="")
    large = report.large_files
    print(f", {large} files over {MAX_FILE_BYTES // 2**20} MB scanned in chunks" if large else "", end="")
    print(f", {len(report.known)} known dependency findings" if report.known else "")
    for msg in report.failures:
        print(f"  FAIL  {msg}")
    for msg in report.warnings:
        print(f"  warn  {msg}")
    for msg in report.known if verbose else []:
        print(f"  known {msg}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("archive", help="output of `docker save <image>`")
    ap.add_argument("--env-file", help="env file whose secret values must not appear in the image (e.g. .env)")
    ap.add_argument("--name", default="", help="image name for the report")
    ap.add_argument("--verbose", action="store_true", help="also list the reviewed, known dependency findings")
    args = ap.parse_args(argv)
    try:
        report = scan_archive(args.archive, load_env_secrets(args.env_file), args.name)
    except (OSError, KeyError, ValueError, tarfile.TarError, json.JSONDecodeError) as exc:
        print(f"[ERROR] cannot scan {args.name or args.archive}: {exc}", file=sys.stderr)
        return 2
    print_report(report, args.verbose)
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
