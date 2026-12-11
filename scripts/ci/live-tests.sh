#!/usr/bin/env bash
# Live Docker Compose test of the images built by `publish-images.sh --dry-run` (GitHub Actions or any Docker host).
#
#   DOCKERHUB_REPO=<user>/<repository> IMAGE_TAG=<commit> bash scripts/ci/live-tests.sh
#
# Starts the whole stack (core + AI profile, offline fake AI provider) from those LOCAL images in its own Compose
# project with fresh volumes, then checks:
#   1. storage ownership: the four document volumes are first created owned by root with a stray root-owned file
#      (the state of volumes made before the fix, as on the first Azure deployment); storage-init must repair them,
#      and every service must be able to write to its volume (owner 10001:10001, directory mode 0700);
#   2. database readiness: no container restarted and no service had to wait for its database, because the
#      PostgreSQL healthchecks only pass once first-start initialisation has finished;
#   3. the live pytest suites (contract, authorisation, end-to-end journey with KYC, claim documents and the
#      policy assistant);
#   4. recovery: both databases and the document services restart cleanly and the files are still there, and an agent
#      workflow paused at human review before the restarts resumes afterwards from its PostgreSQL checkpoint, with
#      the customer's policy and claim unchanged (tests/e2e/test_agent_restart.py, two phases).
#   5. P7 chat memory in PostgreSQL (scripts/ci/memory-pg-checks.sh): Clear chat history removes the conversation
#      rows, checkpoints and rag threads and keeps the request and audit rows; the migration of a simulated pre-P7
#      table keeps every existing value, and a second start migrates nothing.
# Always removes its own containers and volumes at the end (KEEP_STACK=1 keeps them for debugging).
# Never touches the production project ("coverwise") and never pulls CoverWise images.
set -euo pipefail
cd "$(dirname "$0")/../.."

PROJECT="${CI_PROJECT:-coverwise-ci}"
PY="${PYTHON:-python}"
annotate() { "$PY" scripts/ci/annotate.py "$@" || true; }  # sanitized GitHub annotation; no-op outside Actions
die() {
  printf '\nERROR: %s\n' "$*" >&2
  annotate error --title "Live Docker Compose tests" "$*"
  exit 1
}
say() { printf '\n== %s\n' "$*"; }

[[ "$PROJECT" != "coverwise" && "$PROJECT" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid CI project name: $PROJECT"
: "${DOCKERHUB_REPO:?set DOCKERHUB_REPO}" "${IMAGE_TAG:?set IMAGE_TAG}"
[[ -f .env ]] || die ".env missing (CI creates a throwaway one with generate-env.sh --with-ai)"
grep -qx 'AI_PROVIDER=fake' .env || die "live tests require AI_PROVIDER=fake in .env (no paid AI calls)"

export DOCKERHUB_REPO IMAGE_TAG COVERWISE_AI=true FRONTEND_VARIANT=-ai COMPOSE_PROFILES=ai
FILES=(-f docker-compose.yml -f scripts/deploy/docker-compose.hub.yml -f scripts/ci/docker-compose.ci.yml)
dc() { docker compose -p "$PROJECT" "${FILES[@]}" --profile ai "$@"; }

cleanup() {
  local rc=$?
  if (( rc != 0 )); then
    echo "::group::Diagnostics (containers and last log lines)"
    dc ps -a || true
    dc logs --no-color --tail 60 || true
    echo "::endgroup::"
    # container states only (no log text) as annotations: readable on the public run page without a sign-in
    local bad
    # '|' separated: Health is empty for containers without a healthcheck, which shifted space-separated columns
    bad="$(dc ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' 2>/dev/null \
      | awk -F'|' '($2 != "running" && !($2 == "exited" && $4 == "0")) || $3 == "unhealthy"' | head -n 10 || true)"
    if [[ -n "$bad" ]]; then
      annotate error --title "Containers not healthy" "$(tr '\n' ';' <<< "$bad")"
    fi
  fi
  if [[ "${KEEP_STACK:-0}" == "1" ]]; then
    echo "KEEP_STACK=1: left project $PROJECT running"
  else
    dc down -v --remove-orphans >/dev/null 2>&1 || true
  fi
  exit "$rc"
}
trap cleanup EXIT

wait_gateway_ok() {  # wait_gateway_ok <attempts>: every service healthy through the gateway (5 s apart)
  local body=""
  for _ in $(seq 1 "$1"); do
    body="$(curl -sS -m 5 http://127.0.0.1:8000/health/services 2>/dev/null || true)"
    # the overall status (first key, before "gateway"): every service's own "status":"ok" also appears in the body
    if [[ "$body" == *'"status":"ok","gateway"'* ]]; then return 0; fi
    sleep 5
  done
  echo "last health response: ${body:-<none>}" >&2
  return 1
}

for svc in auth-service customer-service catalog-service quote-service policy-service payment-service \
  claims-service notification-service api-gateway document-service rag-service agent-service frontend-ai; do
  image="$DOCKERHUB_REPO:$svc-$IMAGE_TAG"
  docker image inspect "$image" >/dev/null 2>&1 || die "image not built locally: $image (run publish-images.sh --dry-run first)"
done
docker pull --quiet postgres:16-alpine >/dev/null
docker pull --quiet pgvector/pgvector:pg16 >/dev/null

say "Starting from a clean project $PROJECT"
dc down -v --remove-orphans >/dev/null 2>&1 || true

say "Simulating document volumes created before the fix (owned by root, with a root-owned file)"
dc create --no-build --pull never storage-init ai-storage-init >/dev/null   # creates the volumes, runs nothing
for vol in kycdocs claimdocs knowledgeblobs aiusage; do
  docker run --rm --network none -v "${PROJECT}_${vol}:/v" postgres:16-alpine \
    sh -c 'mkdir -p /v/legacy && echo old > /v/legacy/stale.txt && chown -R 0:0 /v && chmod 0755 /v'
done

say "Starting the stack (core + AI profile, fake AI provider)"
START=$SECONDS
dc up -d --no-build --pull never

say "Waiting for every service to report healthy through the gateway"
wait_gateway_ok 90 || die "stack not healthy after 450s"
echo "healthy after $((SECONDS - START))s"

say "Waiting for the one-shot jobs"
for job in storage-init ai-storage-init knowledge-db-init knowledge-seed; do
  id="$(dc ps -a -q "$job" | head -n1)"
  [[ -n "$id" ]] || die "$job container not found"
  code="$(timeout 600 docker wait "$id" || echo timeout)"
  if [[ "$code" != "0" ]]; then
    dc logs --no-color --tail 30 "$job" >&2 || true
    die "$job exited with $code"
  fi
  echo "  $job: exit 0"
done
dc logs --no-color storage-init ai-storage-init | grep 'storage ok' || die "storage-init did not report its volumes"

STORAGE=(customer-service:/data/kyc-documents claims-service:/data/claim-documents
  document-service:/data/blobs document-service:/data/ai-usage rag-service:/data/ai-usage agent-service:/data/ai-usage)
check_storage() {  # check_storage <phase>: owner, mode and write/read/delete as the service user, in each service
  local pair svc dir
  for pair in "${STORAGE[@]}"; do
    svc="${pair%%:*}"
    dir="${pair#*:}"
    dc exec -T "$svc" python - "$dir" "$1" < scripts/ci/storage_check.py || die "storage check failed: $svc $dir ($1)"
  done
}

say "Storage ownership and write access (KYC, claim documents, knowledge blobs, AI usage)"
check_storage start

say "Database readiness: no restarts, no service had to wait for its database"
restarts="$(docker inspect -f '{{.Name}} {{.RestartCount}}' $(dc ps -a -q) | awk '$2 != 0')"
[[ -z "$restarts" ]] || die "containers restarted during startup (database not ready?): $restarts"
waits="$(dc logs --no-color | grep -c 'database not ready' || true)"
[[ "$waits" == "0" ]] || die "$waits database waits logged: a service started before its database was ready"
echo "  no restarts and no database waits"

say "Live test suites (contract, authorisation, end-to-end incl. KYC, claim documents, assistant)"
JUNIT="$(mktemp "${TMPDIR:-/tmp}/coverwise-live-junit.XXXXXX")"
# shellcheck source=scripts/ci/memory-pg-checks.sh
source scripts/ci/memory-pg-checks.sh  # the working directory is the repository root (cd above)
export MEMORY_CHECK_STATE
MEMORY_CHECK_STATE="$(mktemp "${TMPDIR:-/tmp}/coverwise-memory-check.XXXXXX")"
if ! GATEWAY_URL=http://127.0.0.1:8000 "$PY" -m pytest tests -q -rfE -p no:cacheprovider --junitxml "$JUNIT"; then
  annotate junit "$JUNIT" --title-prefix "Live test failed"
  rm -f -- "$JUNIT"
  LOGS="$(mktemp "${TMPDIR:-/tmp}/coverwise-live-logs.XXXXXX")"
  dc logs --no-color > "$LOGS" 2>/dev/null || true
  annotate logs "$LOGS"  # counts of the services' warnings/errors/5xx, allow-listed fields only
  rm -f -- "$LOGS"
  die "live test suites failed (failing tests are annotated above)"
fi
rm -f -- "$JUNIT"

say "Clear chat history, checked directly in PostgreSQL (conversations, checkpoints, rag threads; kept: request, audit)"
memory_clear_check "$MEMORY_CHECK_STATE"
rm -f -- "$MEMORY_CHECK_STATE"
unset MEMORY_CHECK_STATE

say "Recovery: pause an agent workflow at human review, then restart both databases and the services"
export AGENT_RESTART_STATE
AGENT_RESTART_STATE="$(mktemp "${TMPDIR:-/tmp}/coverwise-agent-restart.XXXXXX")"
agent_phase() {  # agent_phase prepare|verify
  AGENT_RESTART_PHASE="$1" GATEWAY_URL=http://127.0.0.1:8000 "$PY" -m pytest tests/e2e/test_agent_restart.py -q -rfEs -p no:cacheprovider \
    || { rm -f -- "$AGENT_RESTART_STATE"; die "paused agent workflow check failed ($1)"; }
}
agent_phase prepare
dc restart postgres knowledge-db
wait_gateway_ok 60 || die "stack not healthy after the database restart"
dc restart customer-service claims-service document-service rag-service agent-service
wait_gateway_ok 60 || die "stack not healthy after the service restart"
plans="$(curl -sS -m 10 'http://127.0.0.1:8000/api/catalog/plans?category=health' || true)"
[[ "$plans" == *'"name"'* ]] || die "catalog returned no plans after the restarts"
for pair in "${STORAGE[@]}"; do
  dc exec -T "${pair%%:*}" test -f "${pair#*:}/.persist-start" || die "files lost after restart: $pair"
done
check_storage restart
say "Paused agent workflow after the restarts (checkpoint restored, core data unchanged, resume)"
agent_phase verify
rm -f -- "$AGENT_RESTART_STATE"

say "PostgreSQL migration of an existing pre-P7 chat table (disposable CI database), then run it again"
memory_migration_check
say "Chat memory on the migrated table"
GATEWAY_URL=http://127.0.0.1:8000 "$PY" -m pytest tests/e2e/test_chat_memory.py -q -rfE -p no:cacheprovider \
  || die "chat memory failed on the migrated table"

echo
echo "Live Docker Compose tests passed for $DOCKERHUB_REPO:*-$IMAGE_TAG"
