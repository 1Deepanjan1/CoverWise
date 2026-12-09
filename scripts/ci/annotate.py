"""Sanitized GitHub Actions error annotations for CI failures (shown on the run's public summary page).

The GitHub repository is public and its step logs need a sign-in, so failures are summarised as annotations that
anyone can read. Every message is sanitized first:
  * the exact values of secret-looking variables in .env (PASSWORD/SECRET/TOKEN/KEY) become ***;
  * token-shaped strings become *** (JWTs, Bearer tokens, Docker Hub / GitHub / AWS / OpenAI-style keys, private
    key blocks), and so do credentials in URLs and NAME=value / "name": "value" pairs with secret-looking names;
  * messages are cut to one short line and encoded as GitHub workflow commands require (%, CR, LF; plus : and ,
    in properties), so a message can never inject another workflow command.

    python scripts/ci/annotate.py error --title "Live Docker Compose tests" "storage check failed: ..."
    python scripts/ci/annotate.py junit results.xml [--title-prefix "Live tests"]

Outside GitHub Actions (GITHUB_ACTIONS != "true") nothing is printed, so local runs are unchanged. Never fails the
caller: any error here is swallowed and the exit code is always 0.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET  # noqa: S405 - parses the JUnit file pytest just wrote in this job
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAX_MESSAGE = 400
MAX_ANNOTATIONS = 10  # GitHub shows at most 10 error annotations per step
SENSITIVE_VAR_NAME = r"[A-Za-z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|ACCESS_KEY|PRIVATE_KEY|_KEY)"

PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),  # JWT
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\bdckr_pat_[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
]
URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
ASSIGNMENT = re.compile(rf"(?i)\b({SENSITIVE_VAR_NAME})(\s*[=:]\s*)(['\"]?)[^\s'\",;)]+")
JSON_PAIR = re.compile(r"(?i)(\"[a-z0-9_]*(?:password|secret|token|api_key|apikey)[a-z0-9_]*\"\s*:\s*)\"[^\"]*\"")


def env_secret_values(env_file: Path) -> list[str]:
    values = []
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(rf"^\s*({SENSITIVE_VAR_NAME})\s*=\s*(.+?)\s*$", line)
            if m:
                value = m.group(2).strip("'\"")
                if len(value) >= 6:
                    values.append(value)
    return sorted(set(values), key=len, reverse=True)  # longest first, so no partial leftovers


def sanitize(text: str, secrets: list[str]) -> str:
    for value in secrets:
        text = text.replace(value, "***")
    for pattern in PATTERNS:
        text = pattern.sub("***", text)
    text = URL_CREDENTIALS.sub(r"\1***@", text)
    text = ASSIGNMENT.sub(r"\1\2\3***", text)
    text = JSON_PAIR.sub(r'\1"***"', text)
    text = " ".join(text.split())  # one line
    if len(text) > MAX_MESSAGE:
        text = text[: MAX_MESSAGE - 3] + "..."
    return text


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def command(message: str, title: str, file: str | None = None, secrets: list[str] | None = None) -> str:
    secrets = secrets or []
    props = [f"title={_escape_property(sanitize(title, secrets)[:120])}"]
    if file:
        props.insert(0, f"file={_escape_property(file)}")
    return f"::error {','.join(props)}::{_escape_data(sanitize(message, secrets))}"


def junit_failures(path: Path, path_prefix: str = "") -> list[tuple[str, str, str]]:
    """(test id, file, short failure message) for every failed or errored test case."""
    root = ET.parse(path).getroot()  # noqa: S314 - our own pytest output, not untrusted input
    out = []
    for case in root.iter("testcase"):
        for tag in ("failure", "error"):
            node = case.find(tag)
            if node is None:
                continue
            classname, name = case.get("classname", ""), case.get("name", "")
            file = f"{path_prefix}{classname.replace('.', '/')}.py" if classname else ""
            message = node.get("message") or ""
            if not message:
                lines = (node.text or "").strip().splitlines()
                message = lines[-1] if lines else ""
            out.append((f"{classname}::{name}" if classname else name, file, f"{tag}: {message}"))
    return out


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", default=str(ROOT / ".env"))
    sub = parser.add_subparsers(dest="mode", required=True)
    err = sub.add_parser("error")
    err.add_argument("--title", default="CI failure")
    err.add_argument("message", nargs="+")
    jun = sub.add_parser("junit")
    jun.add_argument("path")
    jun.add_argument("--title-prefix", default="Test failed")
    jun.add_argument("--path-prefix", default="", help="directory of the suite relative to the repository root")
    args = parser.parse_args(argv)

    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    secrets = env_secret_values(Path(args.env_file))
    if args.mode == "error":
        print(command(" ".join(args.message), args.title, secrets=secrets), flush=True)
        return
    path = Path(args.path)
    if not path.is_file():
        return
    failures = junit_failures(path, args.path_prefix)
    for test_id, file, message in failures[:MAX_ANNOTATIONS]:
        print(command(message, f"{args.title_prefix}: {test_id}", file=file or None, secrets=secrets), flush=True)
    if len(failures) > MAX_ANNOTATIONS:
        more = len(failures) - MAX_ANNOTATIONS
        print(command(f"{more} more failing tests (see the step log)", args.title_prefix, secrets=secrets), flush=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:  # noqa: BLE001 - annotations are best-effort and must never break the CI step
        print(f"annotation skipped ({type(exc).__name__})", file=sys.stderr)  # class name only, never the text
    sys.exit(0)
