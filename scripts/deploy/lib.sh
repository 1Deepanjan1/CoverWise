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

# Optional AI services (compose profile "ai"): on when .env has COMPOSE_PROFILES containing "ai"
# (scripts/deploy/ai-profile.sh on|off). Their data lives in a separate pgvector container.
AI_SERVICES=(document-service rag-service)
KNOWLEDGE_DATABASES=(knowledge:rag documents:document)   # coverwise_<db>:<owner role cw_...>
AI_FILE_VOLUMES=(knowledgeblobs aiusage)
ai_enabled() { [[ -f .env ]] && grep -Eq '^COMPOSE_PROFILES=([^#]*,)?ai(,|$|[[:space:]])' .env; }
PROFILE_ARGS=()
if ai_enabled; then
  PROFILE_ARGS=(--profile ai)
  SERVICES+=("${AI_SERVICES[@]}")
  FILE_VOLUMES+=("${AI_FILE_VOLUMES[@]}")
fi
is_ai_service() { [[ " ${AI_SERVICES[*]} " == *" $1 "* ]]; }

SUDO=""
if ! docker info >/dev/null 2>&1; then SUDO="sudo"; fi
D() { $SUDO docker "$@"; }
C() {
  $SUDO docker compose -p "$PROJECT" -f docker-compose.yml -f scripts/deploy/docker-compose.prod.yml \
    "${PROFILE_ARGS[@]}" "$@"
}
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
  if ai_enabled; then  # AI routes exist (401 without a token, not 404) and still require a login
    curl -sS -o /dev/null -w '%{http_code}' -X POST "$base/api/assistant/chat" | grep -q 401 || return 1
    curl -sS -o /dev/null -w '%{http_code}' "$base/api/documents" | grep -q 401 || return 1
  fi
  echo "smoke ok: $base"
}

image_of() { echo "${PROJECT}-$1"; }

wait_knowledge_seed() {  # the one-shot knowledge-seed job must finish with exit code 0
  ai_enabled || return 0
  local id code
  id="$(C ps -a -q knowledge-seed 2>/dev/null | head -n1)"
  [[ -n "$id" ]] || { echo "knowledge-seed container not found" >&2; return 1; }
  code="$(timeout "${1:-600}" $SUDO docker wait "$id" 2>/dev/null || echo timeout)"
  if [[ "$code" != "0" ]]; then
    echo "knowledge-seed failed (exit $code); last log lines:" >&2
    C logs --tail 30 knowledge-seed >&2 || true
    return 1
  fi
  echo "knowledge base seeded"
}
