#!/bin/bash
# Knowledge database init (docker-compose profile "ai"). IDEMPOTENT, run in two ways:
#   - by the postgres entrypoint on an empty volume (docker-entrypoint-initdb.d, local socket);
#   - on every start by the one-shot knowledge-db-init job (PGHOST=knowledge-db), so databases added in later releases
#     (coverwise_agent) are also created on volumes that already exist. Existing roles, passwords and data are kept.
# One pgvector PostgreSQL container, one database per AI service, each owned by its own restricted login role:
#   coverwise_knowledge  (rag-service: chunks + embeddings, conversations, feedback)         -> cw_rag
#   coverwise_documents  (document-service: document metadata and versions)                 -> cw_document
#   coverwise_agent      (agent-service: runs, audit steps, review tasks, LangGraph checkpoints) -> cw_agent
# The pgvector extension is created here by the superuser, so cw_rag never needs superuser rights.
# Passwords come from environment variables (see .env.example) — never hardcoded.
set -euo pipefail

declare -A ROLE_DB=([rag]=coverwise_knowledge [document]=coverwise_documents [agent]=coverwise_agent)
for svc in rag document agent; do
  var="$(echo "${svc}" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD"
  pw="${!var:-}"
  if [[ -z "$pw" ]]; then
    # An older .env may lack AGENT_DB_PASSWORD on a first start; knowledge-db-init (which requires it) creates it later.
    if [[ "$svc" == agent && "${REQUIRE_ALL_DB_PASSWORDS:-0}" != "1" ]]; then
      echo "note: AGENT_DB_PASSWORD is not set; coverwise_agent will be created by the knowledge-db-init job"
      continue
    fi
    echo "missing ${var}" >&2
    exit 1
  fi
  db="${ROLE_DB[$svc]}"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
       -v role="cw_${svc}" -v db="${db}" -v pw="${pw}" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', :'role', :'pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'db', :'role')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO :"role";
SQL
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "${db}" \
       -c "REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT ALL ON SCHEMA public TO cw_${svc};"
done
# Last step on purpose: the knowledge-db healthcheck waits for this extension, so "healthy" means init finished.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname coverwise_knowledge -c "CREATE EXTENSION IF NOT EXISTS vector;"
echo "CoverWise knowledge databases, restricted roles and pgvector are in place."
