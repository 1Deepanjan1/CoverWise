#!/usr/bin/env bash
# Isolated staging rehearsal on the Azure VM: build and test new images, and rehearse the upgrade and rollback,
# without touching the live "coverwise" stack. See docs/deployment-claim-documents.md.
#
# Run from a SEPARATE checkout (never the live deployment directory), e.g. ~/coverwise-staging:
#   bash scripts/vm/staging.sh preflight       # read-only checks + snapshot of the live containers
#   bash scripts/vm/staging.sh up              # baseline: staging copy of the CURRENT live images + test data
#   bash scripts/vm/staging.sh upgrade         # build new claims/gateway/frontend, swap them like production
#   bash scripts/vm/staging.sh test            # image unit tests (incl. Tesseract) + live e2e on staging
#   bash scripts/vm/staging.sh rollback-drill  # back to the live images, verify, then forward again
#   bash scripts/vm/staging.sh tunnel          # how to open the staging UI from your laptop
#   bash scripts/vm/staging.sh down            # remove staging containers, volumes and image tags
#   bash scripts/vm/staging.sh all             # preflight + up + upgrade + test + rollback-drill
#
# Every command ends by checking that the live containers are the same ones, still running, never restarted.
set -euo pipefail
cd "$(dirname "$0")/../.."

PROJECT=coverwise-staging
LIVE_PROJECT=${LIVE_PROJECT:-coverwise}
GATEWAY_PORT=${STAGING_GATEWAY_PORT:-18000}
FRONTEND_PORT=${STAGING_FRONTEND_PORT:-15173}
STATE=.staging                      # git-ignored (.staging/ is in .gitignore)
CHANGED=(claims-service api-gateway)
UNCHANGED=(auth-service customer-service catalog-service quote-service policy-service payment-service notification-service)
BACKEND=("${UNCHANGED[@]}" "${CHANGED[@]}")

SUDO=""
if ! docker info >/dev/null 2>&1; then SUDO="sudo"; fi
D() { $SUDO docker "$@"; }
C() {
  $SUDO env CLAIMS_TAG="${CLAIMS_TAG:-live}" GATEWAY_TAG="${GATEWAY_TAG:-live}" \
    STAGING_GATEWAY_PORT="$GATEWAY_PORT" STAGING_FRONTEND_PORT="$FRONTEND_PORT" \
    docker compose -p "$PROJECT" -f docker-compose.yml -f docker-compose.staging.yml "$@"
}
psql_q() { C exec -T postgres psql -U postgres -d "$1" -tAc "$2"; }
say() { printf '\n== %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

live_ids() {  # name, container id, start time, restart count of every live container
  D ps -q --filter "label=com.docker.compose.project=${LIVE_PROJECT}" |
    xargs -r $SUDO docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} {{.RestartCount}} {{.State.Status}}' | sort
}

check_live() {
  [ -f "$STATE/live-before.txt" ] || return 0
  if diff -q "$STATE/live-before.txt" <(live_ids) >/dev/null; then
    echo "Live stack unchanged: $(wc -l <"$STATE/live-before.txt") containers, same ids, none restarted."
  else
    echo "WARNING: the live containers differ from the preflight snapshot:" >&2
    diff "$STATE/live-before.txt" <(live_ids) >&2 || true
    exit 1
  fi
}

compose_version_ok() {  # v2.24.0 or later
  local v; v=$(D compose version --short 2>/dev/null | sed 's/^v//')
  [ -n "$v" ] && [ "$(printf '2.24.0\n%s\n' "$v" | sort -V | head -1)" = "2.24.0" ]
}

wait_http() {  # url, seconds
  local i
  for ((i = 0; i < $2; i++)); do curl -fsS -o /dev/null "$1" 2>/dev/null && return 0; sleep 1; done
  return 1
}

CORE=(auth customer catalog quote policy payment claims notification)
core_health_ok() {  # all 8 core services report ok through the gateway (works for old and new gateways)
  local body svc; body=$(curl -fsS "http://127.0.0.1:${GATEWAY_PORT}/health/services") || return 1
  for svc in "${CORE[@]}"; do
    echo "$body" | grep -q "\"${svc}\":{\"status\":\"ok\"" || { echo "${svc} not ok: $body" >&2; return 1; }
  done
}

new_health_ok() {  # new gateway: overall "ok", and the AI services are not part of this deployment
  local body; body=$(curl -fsS "http://127.0.0.1:${GATEWAY_PORT}/health/services") || return 1
  core_health_ok || return 1
  echo "$body" | grep -q '"status":"ok","gateway"' || { echo "overall not ok: $body" >&2; return 1; }
  if echo "$body" | grep -qE '"(document|rag)"'; then echo "AI services still listed: $body" >&2; return 1; fi
}

http_code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

admin_token() {
  local email pw
  email=$(grep -E '^ADMIN_EMAIL=' .env | cut -d= -f2-)
  pw=$(grep -E '^ADMIN_PASSWORD=' .env | cut -d= -f2-)
  curl -fsS -H 'Content-Type: application/json' -d "{\"email\":\"${email}\",\"password\":\"${pw}\"}" \
    "http://127.0.0.1:${GATEWAY_PORT}/api/auth/login" | sed -E 's/.*"access_token":"([^"]+)".*/\1/'
}

counts() {  # row counts that must survive every swap
  printf 'users=%s policies=%s payments=%s claims=%s claim_events=%s claim_documents=%s files=%s\n' \
    "$(psql_q coverwise_auth 'select count(*) from users')" \
    "$(psql_q coverwise_policy 'select count(*) from policies')" \
    "$(psql_q coverwise_payment 'select count(*) from payments')" \
    "$(psql_q coverwise_claims 'select count(*) from claims')" \
    "$(psql_q coverwise_claims 'select count(*) from claim_events')" \
    "$(psql_q coverwise_claims "select case when to_regclass('public.claim_documents') is null then 'none' else (select count(*)::text from claim_documents) end")" \
    "$(C exec -T claims-service sh -c 'find /data/claim-documents -type f 2>/dev/null | wc -l' 2>/dev/null || echo n/a)"
}

swap() {  # tag, services... — recreate services with the given image tag and measure the API gap
  local tag=$1; shift
  local log="$STATE/poll-$tag.log"; : >"$log"
  ( while :; do
      code=$(curl -s -o /dev/null -m 2 -w '%{http_code}' "http://127.0.0.1:${GATEWAY_PORT}/api/catalog/plans" || true)
      echo "$(date +%s.%N) $code" >>"$log"; sleep 0.5
    done ) &
  local poller=$!
  if ! CLAIMS_TAG=$tag GATEWAY_TAG=$tag C up -d --no-deps --no-build --pull never --wait --wait-timeout 180 "$@"; then
    kill "$poller" 2>/dev/null || true; die "Swap to :$tag did not become healthy."
  fi
  wait_http "http://127.0.0.1:${GATEWAY_PORT}/api/catalog/plans" 60 || true
  sleep 2; kill "$poller" 2>/dev/null || true; wait "$poller" 2>/dev/null || true
  local bad; bad=$(awk '$2 != "200"' "$log" | wc -l)
  echo "API unavailable for about $(awk -v n="$bad" 'BEGIN{printf "%.1f", n*0.5}') s while swapping $* (${bad} failed polls)."
}

run_e2e() {  # test files...
  C --profile tests run --rm -e STAGING_TEST_FILES="$*" staging-tests
}

cmd_preflight() {
  say "Preflight (read-only)"
  command -v docker >/dev/null || die "docker not found"
  D compose version >/dev/null || die "docker compose v2 not found"
  compose_version_ok || die "Docker Compose $(D compose version --short) is too old: v2.24.0+ is needed for !reset/!override. Nothing was changed."
  echo "Compose $(D compose version --short) OK; docker via '${SUDO:-direct}'"

  local live_dir here
  live_dir=$(D ps -q --filter "label=com.docker.compose.project=${LIVE_PROJECT}" | head -1 |
    xargs -r $SUDO docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}')
  [ -n "$live_dir" ] || die "No running containers for live project '${LIVE_PROJECT}' (set LIVE_PROJECT=...)."
  here=$(pwd -P)
  [ "$here" != "$(readlink -f "$live_dir")" ] || die "This is the live deployment directory (${live_dir}). Use a separate checkout."
  echo "Live project '${LIVE_PROJECT}' runs from ${live_dir}; staging runs from ${here}"

  for port in "$GATEWAY_PORT" "$FRONTEND_PORT"; do
    if ss -ltn | grep -q ":${port} " && ! D ps --format '{{.Names}}' | grep -q "^${PROJECT}-"; then
      die "Port ${port} is already in use. Set STAGING_GATEWAY_PORT / STAGING_FRONTEND_PORT."
    fi
  done

  echo "Memory:"; free -m | head -2
  local avail; avail=$(free -m | awk '/^Mem:/ {print $7}')
  [ "${avail:-0}" -ge 1500 ] || die "Only ${avail} MB memory available; staging needs about 1.5 GB. Nothing was started."
  echo "Disk (Docker root):"; df -h "$(D info -f '{{.DockerRootDir}}')" | tail -1
  local free_gb; free_gb=$(df -BG --output=avail "$(D info -f '{{.DockerRootDir}}')" | tail -1 | tr -dc 0-9)
  [ "${free_gb:-0}" -ge 5 ] || die "Only ${free_gb} GB free disk for Docker; staging needs about 5 GB."

  echo "Live images:"
  D ps --filter "label=com.docker.compose.project=${LIVE_PROJECT}" --format '  {{.Label "com.docker.compose.service"}}  {{.Image}}  {{.Status}}'
  mkdir -p "$STATE"
  if [ ! -f "$STATE/live-before.txt" ]; then live_ids >"$STATE/live-before.txt"; echo "Saved live snapshot to $STATE/live-before.txt"; fi
  check_live
}

make_env() {
  [ -f .env ] && { echo ".env already exists here (staging-only secrets); keeping it."; return; }
  rnd() { openssl rand -hex "$1"; }
  {
    echo "# STAGING ONLY - generated by scripts/vm/staging.sh. Random test secrets; no production values."
    echo "JWT_SECRET=$(rnd 32)"
    echo "INTERNAL_SERVICE_TOKEN=$(rnd 32)"
    echo "JWT_EXPIRE_MINUTES=60"
    echo "ADMIN_EMAIL=admin@coverwise.test"
    echo "ADMIN_PASSWORD=Stg-$(rnd 6)-Ad1"
    echo "DEMO_EMAIL=demo@coverwise.test"
    echo "DEMO_PASSWORD=Stg-$(rnd 6)-De1"
    echo "CORS_ORIGINS=http://localhost:${FRONTEND_PORT},http://127.0.0.1:${FRONTEND_PORT}"
    echo "POSTGRES_SUPERUSER_PASSWORD=$(rnd 24)"
    for svc in AUTH CUSTOMER CATALOG QUOTE POLICY PAYMENT CLAIMS NOTIFICATION; do echo "${svc}_DB_PASSWORD=$(rnd 24)"; done
    echo "AI_PROVIDER=fake"
  } >.env
  chmod 600 .env
  echo "Created staging .env (chmod 600) with random test-only secrets."
}

cmd_up() {
  [ -f "$STATE/live-before.txt" ] || cmd_preflight
  say "Tagging copies of the live images as coverwise-staging/<service>:live (adds tags only)"
  local svc img
  for svc in "${BACKEND[@]}"; do
    img=$(D ps -q --filter "label=com.docker.compose.project=${LIVE_PROJECT}" --filter "label=com.docker.compose.service=${svc}" | head -1 |
      xargs -r $SUDO docker inspect -f '{{.Image}}')
    [ -n "$img" ] || die "No live container for ${svc}."
    D tag "$img" "coverwise-staging/${svc}:live"
    echo "  ${svc} -> ${img:7:12}"
  done
  make_env

  say "Starting the baseline (current live versions, without the frontend) on 127.0.0.1:${GATEWAY_PORT}"
  C up -d --no-build --pull never --wait --wait-timeout 240 postgres "${BACKEND[@]}"
  core_health_ok || die "Baseline core services are not healthy."
  echo "Baseline healthy (8 core services)"
  say "Creating baseline test data (customer journey e2e against the current versions)"
  run_e2e tests/e2e/test_customer_journey.py
  counts | tee "$STATE/counts-baseline.txt"
  check_live
}

cmd_upgrade() {
  say "Building the new images from this checkout (one at a time, to go easy on the live stack)"
  local svc
  for svc in "${CHANGED[@]}" frontend; do CLAIMS_TAG=new GATEWAY_TAG=new C build "$svc"; done
  say "Upgrading claims-service + api-gateway the way production will be upgraded"
  swap new "${CHANGED[@]}"
  C up -d --no-deps --no-build --pull never frontend
  wait_http "http://127.0.0.1:${FRONTEND_PORT}/" 60 || die "Frontend did not come up."

  say "Verifying the upgrade"
  new_health_ok || die "New gateway health is not ok."
  echo "Gateway health ok (8 core services, AI services not listed)"
  [ "$(http_code "http://127.0.0.1:${GATEWAY_PORT}/api/documents")" = "404" ] || die "/api/documents should be 404 with AI routes off"
  echo "AI route /api/documents -> 404"
  [ "$(psql_q coverwise_claims "select to_regclass('public.claim_documents') is not null")" = "t" ] || die "claim_documents table missing"
  echo "Table claim_documents created"
  C exec -T claims-service tesseract --version | head -1
  C exec -T claims-service sh -c 'test -w /data/claim-documents' || die "claimdocs volume not writable by appuser"
  echo "claimdocs volume writable by appuser"
  counts | tee "$STATE/counts-upgraded.txt"
  compare_counts "$STATE/counts-baseline.txt" "$STATE/counts-upgraded.txt"
  check_live
}

compare_counts() {  # earlier, later: core rows must be identical (claim_documents/files may only grow)
  local a b; a=$(cut -d' ' -f1-5 "$1"); b=$(cut -d' ' -f1-5 "$2")
  [ "$a" = "$b" ] || die "Row counts changed: before [$a] after [$b]"
  echo "Existing data preserved ($a)"
}

cmd_test() {
  say "claims-service image: unit tests incl. Tesseract OCR (throwaway container, tests mounted read-only)"
  local out
  out=$(D run --rm --user root -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$(pwd -P)/services/claims-service/tests:/app/service/tests:ro" coverwise-staging/claims-service:new \
    sh -c "pip install -q --disable-pip-version-check pytest==8.3.4 && python -m pytest -q -rs -p no:cacheprovider tests" 2>&1) || { echo "$out"; die "claims-service image tests failed"; }
  echo "$out" | tail -3
  if echo "$out" | grep -q "SKIPPED"; then die "Some tests were skipped in the image (Tesseract missing?)"; fi
  say "api-gateway image: unit tests"
  D run --rm --user root -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$(pwd -P)/api-gateway/tests:/app/service/tests:ro" coverwise-staging/api-gateway:new \
    sh -c "pip install -q --disable-pip-version-check pytest==8.3.4 && python -m pytest -q -p no:cacheprovider tests" | tail -2
  say "Live e2e on staging: customer journey + claim documents (upload, OCR checks, admin review)"
  run_e2e tests/e2e/test_customer_journey.py tests/e2e/test_claim_documents.py
  say "Frontend"
  curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/" | grep -q 'id="root"' || die "Frontend did not serve the app"
  echo "Frontend serves the app on 127.0.0.1:${FRONTEND_PORT}"
  counts | tee "$STATE/counts-tested.txt"
  check_live
}

cmd_rollback_drill() {
  [ -f "$STATE/counts-tested.txt" ] || counts >"$STATE/counts-tested.txt"
  say "Rollback drill: claims-service + api-gateway back to the live images"
  swap live "${CHANGED[@]}"
  core_health_ok || die "Old versions are not healthy after rollback."
  echo "Old versions healthy with the extra table and volume present"
  run_e2e tests/e2e/test_customer_journey.py
  local tok; tok=$(admin_token)
  [ "$(http_code -H "Authorization: Bearer ${tok}" "http://127.0.0.1:${GATEWAY_PORT}/api/claims/admin/all")" = "200" ] || die "Old admin claims list failed"
  echo "Old admin claims list works (existing claims readable)"
  counts | tee "$STATE/counts-rolledback.txt"

  say "Rolling forward again"
  swap new "${CHANGED[@]}"
  new_health_ok || die "New versions are not healthy after roll-forward."
  echo "New versions healthy again"
  counts | tee "$STATE/counts-forward.txt"
  local docs_before docs_after
  docs_before=$(grep -o 'claim_documents=[0-9]*' "$STATE/counts-tested.txt"); docs_after=$(grep -o 'claim_documents=[0-9]*' "$STATE/counts-forward.txt")
  [ "$docs_before" = "$docs_after" ] || die "Document rows changed: $docs_before -> $docs_after"
  echo "Uploaded documents kept across rollback and roll-forward ($docs_after)"
  check_live
}

cmd_tunnel() {
  local email; email=$(grep -E '^ADMIN_EMAIL=' .env 2>/dev/null | cut -d= -f2-)
  cat <<EOF

Staging is bound to 127.0.0.1 on the VM only. From your laptop, open a tunnel (keep it running):

  ssh -N -L ${FRONTEND_PORT}:127.0.0.1:${FRONTEND_PORT} -L ${GATEWAY_PORT}:127.0.0.1:${GATEWAY_PORT} azureuser@<vm-address>

Then browse http://localhost:${FRONTEND_PORT}  (staging data only; production is untouched)
Staging admin: ${email:-admin@coverwise.test}; password: run  grep ADMIN_PASSWORD $(pwd -P)/.env  on the VM.
EOF
}

cmd_down() {
  say "Removing staging containers, network and volumes (project ${PROJECT} only)"
  C --profile tests down -v --remove-orphans
  say "Removing staging image tags (the live images keep their own tags)"
  D images --format '{{.Repository}}:{{.Tag}}' | grep '^coverwise-staging/' | xargs -r $SUDO docker image rm >/dev/null || true
  if D volume ls -q | grep -q "^${PROJECT}_"; then die "Staging volumes still present"; fi
  echo "No staging volumes left."
  check_live
}

case "${1:-}" in
  preflight) cmd_preflight ;;
  up) cmd_up ;;
  upgrade) cmd_upgrade ;;
  test) cmd_test ;;
  rollback-drill) cmd_rollback_drill ;;
  tunnel) cmd_tunnel ;;
  down) cmd_down ;;
  all) cmd_preflight; cmd_up; cmd_upgrade; cmd_test; cmd_rollback_drill; cmd_tunnel ;;
  *) sed -n '2,16p' "$0"; exit 2 ;;
esac
