#!/bin/bash
# PostgreSQL init script (docker-compose only; runs once on an empty volume).
# Creates one database + one restricted login role per microservice.
# Each role owns only its database; PUBLIC cannot connect to any service DB.
# Passwords come from environment variables (see .env.example) — never hardcoded.
set -euo pipefail

for svc in auth customer catalog quote policy payment claims notification; do
  var="$(echo "${svc}" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD"
  pw="${!var:?missing ${var}}"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
       -v role="cw_${svc}" -v db="coverwise_${svc}" -v pw="${pw}" <<'SQL'
CREATE ROLE :"role" LOGIN PASSWORD :'pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE :"db" OWNER :"role";
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO :"role";
SQL
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "coverwise_${svc}" \
       -c "REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT ALL ON SCHEMA public TO cw_${svc};"
done
echo "CoverWise databases and restricted roles created."
