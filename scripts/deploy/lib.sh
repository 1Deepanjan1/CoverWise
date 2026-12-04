#!/usr/bin/env bash
# Shared helpers for the deploy scripts (sourced, not run).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

PROJECT="${COVERWISE_PROJECT:-coverwise}"
BACKUP_DIR="${COVERWISE_BACKUPS:-$ROOT/backups}"
KEEP_BACKUPS="${KEEP_BACKUPS:-7}"
SERVICES=(auth-service customer-service catalog-service quote-service policy-service payment-service
  claims-service notification-service api-gateway frontend)
DATABASES=(auth customer catalog quote policy payment claims notification)
FILE_VOLUMES=(claimdocs kycdocs)

SUDO=""
if ! docker info >/dev/null 2>&1; then SUDO="sudo"; fi
D() { $SUDO docker "$@"; }
C() { $SUDO docker compose -p "$PROJECT" -f docker-compose.yml -f scripts/deploy/docker-compose.prod.yml "$@"; }
say() { printf '\n== %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

require_env() {
  [[ -f .env ]] || die ".env missing: run scripts/deploy/generate-env.sh --domain <host> first"
  [[ "$(stat -c %a .env)" == "600" ]] || chmod 600 .env
}

running() { [[ -n "$(C ps -q 2>/dev/null)" ]]; }

wait_healthy() {  # gateway /health/services reports every core service ok
  local deadline=$((SECONDS + ${1:-180})) body=""
  while ((SECONDS < deadline)); do
    body="$(curl -fsS http://127.0.0.1:8000/health/services 2>/dev/null || true)"
    if [[ "$body" == *'"status":"ok"'* ]]; then
      echo "healthy: $body"
      return 0
    fi
    sleep 5
  done
  echo "last health response: ${body:-<none>}" >&2
  return 1
}

smoke() {  # public pages and API through Nginx, as a visitor would see them
  local base="${1:-http://127.0.0.1}"
  curl -fsS -o /dev/null "$base/" || return 1
  curl -fsS "$base/api/catalog/plans?category=health" | grep -q '"name"' || return 1
  curl -fsS -o /dev/null -w '%{http_code}' "$base/api/policies" | grep -q 401 || return 1  # auth enforced
  echo "smoke ok: $base"
}

image_of() { echo "${PROJECT}-$1"; }
