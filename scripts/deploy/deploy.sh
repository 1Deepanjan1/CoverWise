#!/usr/bin/env bash
# (Re)start CoverWise on this VM and verify it; rolls back automatically if the new release isn't healthy.
#
# Two image sources (IMAGE_SOURCE, remembered in .env after the first successful hub deploy):
#   build (default)  backup → keep current images as :previous → build here → start → verify
#   hub              backup → pull <repo>:<service>-<commit> from Docker Hub → start → verify → record the tag
#
#   bash scripts/deploy/deploy.sh                                   # from the release directory (/opt/coverwise/app)
#   SKIP_BACKUP=1 bash scripts/deploy/deploy.sh                     # first install (nothing to back up yet)
#   IMAGE_SOURCE=hub DOCKERHUB_REPO=<user>/coverwise IMAGE_TAG=<commit> bash scripts/deploy/deploy.sh
#
# In hub mode IMAGE_TAG defaults to this release's commit. Images must have been published first
# (publish-images.sh); for a private repository you must be logged in (`docker login`, a Read-only token is enough).
source "$(dirname "$0")/lib.sh"
require_env

if hub_mode; then
  NEW_TAG="${IMAGE_TAG:-$(release_sha)}"
  valid_tag "$NEW_TAG" || die "invalid IMAGE_TAG: $NEW_TAG"
  CURRENT_TAG="$(env_get IMAGE_TAG)"
fi

if running && [[ "${SKIP_BACKUP:-0}" != "1" ]]; then
  say "Backup before deploying"
  bash scripts/deploy/backup.sh
fi

if hub_mode; then
  say "Pulling $DOCKERHUB_REPO:<service>-$NEW_TAG from Docker Hub$(ai_enabled && echo ' (with the AI profile)')"
  export IMAGE_TAG="$NEW_TAG"
  C pull --quiet || die "pull failed; nothing was changed. Published? (publish-images.sh) Logged in? (docker login)"
else
  say "Keeping the current images as :previous (for rollback.sh)"
  for svc in "${SERVICES[@]}"; do
    if D image inspect "$(image_of "$svc"):latest" >/dev/null 2>&1; then
      D image tag "$(image_of "$svc"):latest" "$(image_of "$svc"):previous"
    fi
  done
  say "Building$(ai_enabled && echo ' (with the AI profile)')"
  C build --pull
fi

say "Starting"
if hub_mode; then C up -d --no-build --remove-orphans; else C up -d --remove-orphans; fi

say "Verifying"
if ! wait_healthy "${HEALTH_TIMEOUT:-240}"; then
  echo "New release is unhealthy." >&2
  if hub_mode; then
    if [[ -n "$CURRENT_TAG" && "$CURRENT_TAG" != "$NEW_TAG" ]]; then
      ROLLBACK_TO="$CURRENT_TAG" bash scripts/deploy/rollback.sh
      die "deploy failed: rolled back to images -$CURRENT_TAG (database changes in CoverWise are additive only)"
    fi
    die "deploy failed and no earlier Docker Hub tag is recorded. To rebuild locally instead: IMAGE_SOURCE=build bash scripts/deploy/deploy.sh"
  fi
  if D image inspect "$(image_of api-gateway):previous" >/dev/null 2>&1; then
    bash scripts/deploy/rollback.sh
    die "deploy failed: rolled back to the previous images (database changes in CoverWise are additive only)"
  fi
  die "deploy failed and there is no previous release to roll back to: check  docker compose -p $PROJECT logs"
fi

if hub_mode; then  # the containers now run NEW_TAG: remember it (and the one before, for rollback.sh)
  env_set IMAGE_SOURCE hub
  env_set DOCKERHUB_REPO "$DOCKERHUB_REPO"
  if [[ -n "$CURRENT_TAG" && "$CURRENT_TAG" != "$NEW_TAG" ]]; then env_set IMAGE_TAG_PREVIOUS "$CURRENT_TAG"; fi
  env_set IMAGE_TAG "$NEW_TAG"
fi

smoke "http://127.0.0.1" || die "smoke test through Nginx failed (is Nginx configured? bootstrap-vm.sh does it)"
wait_knowledge_seed 600 || die "knowledge base seeding failed (the core app is up; AI answers need the documents)"

date -u +%Y-%m-%dT%H:%MZ > .deployed_at
if hub_mode; then
  say "Deployed images $DOCKERHUB_REPO:<service>-$NEW_TAG (frontend$FRONTEND_VARIANT)"
else
  say "Deployed. Release: $(cat .release 2>/dev/null || git rev-parse --short HEAD 2>/dev/null || echo unknown)"
fi
