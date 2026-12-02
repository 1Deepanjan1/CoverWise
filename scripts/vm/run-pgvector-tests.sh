#!/usr/bin/env bash
# Run the rag-service test suite against an isolated PostgreSQL + pgvector container on the VM.
# Uses docker-compose.ai-test.yml (separate project "coverwise-ai-test"): it never touches the live stack.
#   bash scripts/vm/run-pgvector-tests.sh          # run, then remove test containers + volume
#   KEEP=1 bash scripts/vm/run-pgvector-tests.sh   # keep the pgvector container running afterwards
set -euo pipefail
cd "$(dirname "$0")/../.."

COMPOSE=(docker compose -f docker-compose.ai-test.yml --env-file .env.ai-test)

command -v docker >/dev/null || { echo "docker not found"; exit 1; }
docker compose version >/dev/null || { echo "docker compose v2 not found"; exit 1; }

if [ ! -f .env.ai-test ]; then
  cp .env.ai-test.example .env.ai-test
  sed -i "s/^AI_TEST_DB_PASSWORD=.*/AI_TEST_DB_PASSWORD=$(openssl rand -hex 24)/" .env.ai-test
  chmod 600 .env.ai-test
  echo "Created .env.ai-test with a random test-only password."
fi
PORT=$(grep -E '^AI_TEST_DB_PORT=' .env.ai-test | cut -d= -f2); PORT=${PORT:-5434}
if ss -ltn 2>/dev/null | grep -q ":${PORT} "; then
  if ! docker ps --format '{{.Names}}' | grep -q '^coverwise-ai-test-pgvector$'; then
    echo "Port ${PORT} is already in use by something else. Set AI_TEST_DB_PORT in .env.ai-test."; exit 1
  fi
fi

echo "== Free memory before:"; free -m | head -2
cleanup() {
  if [ "${KEEP:-0}" != "1" ]; then
    echo "== Removing test containers and volume"; "${COMPOSE[@]}" --profile tests down -v --remove-orphans >/dev/null
  fi
}
trap cleanup EXIT

echo "== Starting isolated pgvector (127.0.0.1:${PORT})"
"${COMPOSE[@]}" up -d --wait pgvector
"${COMPOSE[@]}" exec -T pgvector psql -U cw_rag -d coverwise_knowledge -tAc "SELECT 'postgres ' || current_setting('server_version')"

echo "== Running rag-service tests against pgvector (first run installs Python packages, ~1-2 min)"
set +e
"${COMPOSE[@]}" --profile tests run --rm rag-pgvector-tests
status=$?
set -e
"${COMPOSE[@]}" exec -T pgvector psql -U cw_rag -d coverwise_knowledge -tAc \
  "SELECT 'pgvector ' || extversion FROM pg_extension WHERE extname = 'vector'" || true
"${COMPOSE[@]}" exec -T pgvector psql -U cw_rag -d coverwise_knowledge -tAc \
  "SELECT indexname FROM pg_indexes WHERE tablename = 'chunks' ORDER BY 1" || true
echo "== Test exit code: ${status}"
exit "${status}"
