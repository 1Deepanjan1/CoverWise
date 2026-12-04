#!/usr/bin/env bash
# Build and (re)start CoverWise on this VM: backup → keep current images as :previous → build → start → verify.
# Rolls back automatically if the new release doesn't become healthy.
#
#   bash scripts/deploy/deploy.sh                 # from the release directory (default /opt/coverwise/app)
#   SKIP_BACKUP=1 bash scripts/deploy/deploy.sh   # first install (nothing to back up yet)
source "$(dirname "$0")/lib.sh"
require_env

if running && [[ "${SKIP_BACKUP:-0}" != "1" ]]; then
  say "Backup before deploying"
  bash scripts/deploy/backup.sh
fi

say "Keeping the current images as :previous (for rollback.sh)"
for svc in "${SERVICES[@]}"; do
  if D image inspect "$(image_of "$svc"):latest" >/dev/null 2>&1; then
    D image tag "$(image_of "$svc"):latest" "$(image_of "$svc"):previous"
  fi
done

say "Building$(ai_enabled && echo ' (with the AI profile)')"
C build --pull

say "Starting"
C up -d --remove-orphans

say "Verifying"
if ! wait_healthy 240; then
  echo "New release is unhealthy." >&2
  if D image inspect "$(image_of api-gateway):previous" >/dev/null 2>&1; then
    bash scripts/deploy/rollback.sh
    die "deploy failed: rolled back to the previous images (database changes in CoverWise are additive only)"
  fi
  die "deploy failed and there is no previous release to roll back to: check  docker compose -p $PROJECT logs"
fi
smoke "http://127.0.0.1" || die "smoke test through Nginx failed (is Nginx configured? bootstrap-vm.sh does it)"
wait_knowledge_seed 600 || die "knowledge base seeding failed (the core app is up; AI answers need the documents)"

date -u +%Y-%m-%dT%H:%MZ > .deployed_at
say "Deployed. Release: $(cat .release 2>/dev/null || git rev-parse --short HEAD 2>/dev/null || echo unknown)"
