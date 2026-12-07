#!/usr/bin/env bash
# Switch the optional AI services (compose profile "ai") on or off, then redeploy.
#
#   bash scripts/deploy/ai-profile.sh status
#   bash scripts/deploy/ai-profile.sh on      # pgvector knowledge base + document-service + rag-service + seed job
#   bash scripts/deploy/ai-profile.sh off     # core marketplace only; AI data volumes are kept, not deleted
#
# Edits only COMPOSE_PROFILES and COVERWISE_AI in .env (other values untouched, mode 600 kept). AI_PROVIDER is not
# changed: it stays "fake" (offline, free) unless you configure Azure OpenAI yourself.
source "$(dirname "$0")/lib.sh"
require_env

set_var() {  # set_var NAME VALUE: replace the line, or append it
  if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}

case "${1:-status}" in
  status)
    if ai_enabled; then echo "AI profile: on"; else echo "AI profile: off"; fi
    exit 0 ;;
  on)
    for var in KNOWLEDGE_DB_SUPERUSER_PASSWORD RAG_DB_PASSWORD DOCUMENT_DB_PASSWORD; do
      if ! grep -Eq "^$var=.+" .env; then
        echo "$var=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 40)" >> .env
        echo "added $var to .env"
      fi
    done
    set_var COMPOSE_PROFILES ai
    set_var COVERWISE_AI true ;;
  off)
    if ai_enabled; then
      if running && [[ "${SKIP_BACKUP:-0}" != "1" ]]; then
        say "Backup first, while the knowledge databases are still running"
        bash scripts/deploy/backup.sh
        export SKIP_BACKUP=1
      fi
      say "Stopping the AI services (their volumes are kept)"
      C stop knowledge-seed rag-service document-service ai-storage-init knowledge-db || true
      C rm -f knowledge-seed rag-service document-service ai-storage-init knowledge-db || true
    fi
    set_var COMPOSE_PROFILES ""
    set_var COVERWISE_AI false ;;
  *) die "usage: $0 on|off|status" ;;
esac
chmod 600 .env

say "Redeploying (gateway routes and the frontend image follow COVERWISE_AI)"
if hub_mode && [[ -n "$(env_get IMAGE_TAG)" ]]; then
  export IMAGE_TAG="$(env_get IMAGE_TAG)"  # same published commit; only the frontend variant and profile change
fi
exec bash scripts/deploy/deploy.sh
