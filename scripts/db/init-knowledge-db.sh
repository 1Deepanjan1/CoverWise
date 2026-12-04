#!/bin/bash
# Knowledge database init (docker-compose profile "ai"; runs once on an empty volume).
# One pgvector PostgreSQL container with two databases, each owned by its own restricted login role:
#   coverwise_knowledge  (rag-service: chunks + embeddings, conversations, feedback)  -> cw_rag
#   coverwise_documents  (document-service: document metadata and versions)          -> cw_document
# The pgvector extension is created here by the superuser, so cw_rag never needs superuser rights.
# Passwords come from environment variables (see .env.example) — never hardcoded.
set -euo pipefail

declare -A ROLE_DB=([rag]=coverwise_knowledge [document]=coverwise_documents)
for svc in rag document; do
  var="$(echo "${svc}" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD"
  pw="${!var:?missing ${var}}"
  db="${ROLE_DB[$svc]}"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
       -v role="cw_${svc}" -v db="${db}" -v pw="${pw}" <<'SQL'
CREATE ROLE :"role" LOGIN PASSWORD :'pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE :"db" OWNER :"role";
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO :"role";
SQL
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "${db}" \
       -c "REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT ALL ON SCHEMA public TO cw_${svc};"
done
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname coverwise_knowledge -c "CREATE EXTENSION IF NOT EXISTS vector;"
echo "CoverWise knowledge databases, restricted roles and pgvector created."
