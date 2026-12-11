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
AI_SERVICES=(document-service rag-service agent-service)
KNOWLEDGE_DATABASES=(knowledge:rag documents:document agent:agent)   # coverwise_<db>:<owner role cw_...>
KNOWLEDGE_DATABASES_OPTIONAL=(agent)   # older backups (taken before agent-service existed) do not have it
AI_DB_PASSWORDS=(KNOWLEDGE_DB_SUPERUSER_PASSWORD RAG_DB_PASSWORD DOCUMENT_DB_PASSWORD AGENT_DB_PASSWORD)
AI_FILE_VOLUMES=(knowledgeblobs aiusage)
ai_enabled() { [[ -f .env ]] && grep -Eq '^COMPOSE_PROFILES=([^#]*,)?ai(,|$|[[:space:]])' .env; }
PROFILE_ARGS=()
if ai_enabled; then
  PROFILE_ARGS=(--profile ai)
  SERVICES+=("${AI_SERVICES[@]}")
  FILE_VOLUMES+=("${AI_FILE_VOLUMES[@]}")
fi
is_ai_service() { [[ " ${AI_SERVICES[*]} " == *" $1 "* ]]; }

say() { printf '\n== %s\n' "$*"; }
die() {
  printf '\nERROR: %s\n' "$*" >&2
  # In GitHub Actions only: the same message as a sanitized annotation on the public run page (scripts/ci/annotate.py)
  if [[ "${GITHUB_ACTIONS:-}" == "true" && -f "$ROOT/scripts/ci/annotate.py" ]]; then
    python3 "$ROOT/scripts/ci/annotate.py" --env-file "$ROOT/.env" error --title "$(basename "$0")" "$*" || true
  fi
  exit 1
}

# .env helpers (values here are plain NAME=value lines written by generate-env.sh / this kit)
env_get() { [[ -f .env ]] || return 0; sed -n "s/^$1=//p" .env | tail -n1 | sed -e 's/[[:space:]]#.*$//' -e "s/^[\"']//" -e "s/[\"']$//"; }
env_set() {  # env_set NAME VALUE: replace the line or append it; keeps mode 600
  if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else printf '%s=%s\n' "$1" "$2" >> .env; fi
  chmod 600 .env
}
release_sha() {  # commit of this release: .release (written by push-to-vm.ps1) or git
  local sha
  sha="$(cat .release 2>/dev/null || git rev-parse --short HEAD 2>/dev/null || true)"
  [[ "$sha" =~ ^[0-9a-f]{7,40}$ ]] || die "cannot tell this release's commit (.release missing): pass IMAGE_TAG=<git sha>"
  echo "$sha"
}
valid_repo() { [[ "$1" =~ ^[a-z0-9]+([._-][a-z0-9]+)*/[a-z0-9]+([._-][a-z0-9]+)*$ ]]; }
valid_tag() { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$ ]]; }

# Where images come from: "build" (default: built on this VM) or "hub" (pulled from Docker Hub; images published
# by publish-images.sh). Set IMAGE_SOURCE=hub for the first pull-based deploy; deploy.sh then records it in .env.
IMAGE_SOURCE="${IMAGE_SOURCE:-$(env_get IMAGE_SOURCE)}"
IMAGE_SOURCE="${IMAGE_SOURCE:-build}"
[[ "$IMAGE_SOURCE" == build || "$IMAGE_SOURCE" == hub ]] || die "IMAGE_SOURCE must be build or hub"
hub_mode() { [[ "$IMAGE_SOURCE" == hub ]]; }
DOCKERHUB_REPO="${DOCKERHUB_REPO:-$(env_get DOCKERHUB_REPO)}"
# Frontend image variant follows COVERWISE_AI (frontend-<tag> or frontend-ai-<tag>).
if [[ "$(env_get COVERWISE_AI)" == "true" ]]; then FRONTEND_VARIANT="-ai"; else FRONTEND_VARIANT=""; fi
COMPOSE_FILES=(-f docker-compose.yml -f scripts/deploy/docker-compose.prod.yml)
if hub_mode; then
  valid_repo "$DOCKERHUB_REPO" || die "set DOCKERHUB_REPO=<dockerhub-user>/<repository> (in .env or the environment)"
  COMPOSE_FILES+=(-f scripts/deploy/docker-compose.hub.yml)
fi

SUDO=""
if ! docker info >/dev/null 2>&1; then SUDO="sudo"; fi
D() { $SUDO docker "$@"; }
C() {  # passes the image variables explicitly, so they survive sudo
  local vars=("FRONTEND_VARIANT=$FRONTEND_VARIANT")
  [[ -n "$DOCKERHUB_REPO" ]] && vars+=("DOCKERHUB_REPO=$DOCKERHUB_REPO")
  if hub_mode; then  # the tag only matters for pull/up; ps/exec/logs work with whatever is recorded (or "none")
    local tag="${IMAGE_TAG:-$(env_get IMAGE_TAG)}"
    vars+=("IMAGE_TAG=${tag:-none}")
  fi
  $SUDO env "${vars[@]}" docker compose -p "$PROJECT" "${COMPOSE_FILES[@]}" "${PROFILE_ARGS[@]}" "$@"
}

require_env() {
  [[ -f .env ]] || die ".env missing: run scripts/deploy/generate-env.sh --domain <host> first"
  [[ "$(stat -c %a .env)" == "600" ]] || chmod 600 .env
  if ai_enabled; then ensure_ai_passwords; fi
}

ensure_ai_passwords() {  # adds AI database passwords missing from an older .env (e.g. AGENT_DB_PASSWORD); keeps others
  local var
  for var in "${AI_DB_PASSWORDS[@]}"; do
    if ! grep -Eq "^$var=.+" .env; then
      echo "$var=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 40)" >> .env
      echo "added $var to .env"
    fi
  done
  chmod 600 .env
}

running() { [[ -n "$(C ps -q 2>/dev/null)" ]]; }

# The gateway's OVERALL status: {"status":"ok","gateway":"ok","services":{...}}. Each service's entry also contains
# "status":"ok", so matching that anywhere passed while another service was down or still starting.
health_ok() { [[ "$1" == *'"status":"ok","gateway"'* ]]; }

wait_healthy() {  # gateway /health/services reports every service ok (overall status, not one service's)
  local deadline=$((SECONDS + ${1:-180})) body=""
  while ((SECONDS < deadline)); do
    body="$(curl -fsS http://127.0.0.1:8000/health/services 2>/dev/null || true)"
    if health_ok "$body"; then
      echo "healthy: $body"
      return 0
    fi
    sleep 5
  done
  echo "last health response: ${body:-<none>}" >&2
  return 1
}

status_of() { curl -sS -o /dev/null -w '%{http_code}' "$@" 2>/dev/null || true; }

smoke() {  # public pages and API through Nginx, as a visitor would see them
  # (no `curl -f | grep -q` pipelines: with pipefail a 401 or an early grep exit would fail the check)
  local base="${1:-http://127.0.0.1}" body
  [[ "$(status_of "$base/")" == 200 ]] || { echo "smoke: / is not 200" >&2; return 1; }
  body="$(curl -sS "$base/api/catalog/plans?category=health" 2>/dev/null || true)"
  [[ "$body" == *'"name"'* ]] || { echo "smoke: catalog returned no plans" >&2; return 1; }
  [[ "$(status_of "$base/api/policies")" == 401 ]] || { echo "smoke: /api/policies is not 401" >&2; return 1; }
  if ai_enabled; then  # AI routes exist (401 without a token, not 404) and still require a login
    [[ "$(status_of -X POST "$base/api/assistant/chat")" == 401 ]] || { echo "smoke: assistant not 401" >&2; return 1; }
    [[ "$(status_of "$base/api/documents")" == 401 ]] || { echo "smoke: documents not 401" >&2; return 1; }
    [[ "$(status_of "$base/api/agents/runs")" == 401 ]] || { echo "smoke: agents not 401" >&2; return 1; }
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
