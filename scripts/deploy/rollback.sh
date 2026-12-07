#!/usr/bin/env bash
# Go back to the images that ran before the last deploy.sh.
#
#   bash scripts/deploy/rollback.sh               # build mode: images tagged :previous
#                                                 # hub mode:   the Docker Hub tag recorded as IMAGE_TAG_PREVIOUS
#   bash scripts/deploy/rollback.sh <commit>      # hub mode: any published commit, e.g. 39ff5f9
#
# Data is not touched: CoverWise schema changes are additive (new tables only), so older images keep working
# with newer databases. To return data to an earlier point as well, use restore.sh with a backup.
source "$(dirname "$0")/lib.sh"

if hub_mode; then
  CURRENT_TAG="$(env_get IMAGE_TAG)"
  TARGET="${ROLLBACK_TO:-${1:-$(env_get IMAGE_TAG_PREVIOUS)}}"
  [[ -n "$TARGET" ]] || die "no previous Docker Hub tag recorded: pass one, e.g. rollback.sh <commit>"
  valid_tag "$TARGET" || die "invalid tag: $TARGET"
  say "Rolling back to $DOCKERHUB_REPO:<service>-$TARGET"
  export IMAGE_TAG="$TARGET"
  # The images of the previous tag are normally still on this VM; pull only fills in what is missing.
  C pull --quiet || echo "warning: pull failed (not logged in?); using the images already on this VM" >&2
  C up -d --no-build --force-recreate "${SERVICES[@]}"
  wait_healthy "${HEALTH_TIMEOUT:-240}" || die "images -$TARGET are not healthy either: check  docker compose -p $PROJECT logs"
  if [[ "$CURRENT_TAG" != "$TARGET" ]]; then
    env_set IMAGE_TAG "$TARGET"
    [[ -n "$CURRENT_TAG" ]] && env_set IMAGE_TAG_PREVIOUS "$CURRENT_TAG"
  fi
  smoke "http://127.0.0.1" || echo "warning: smoke test through Nginx failed" >&2
  say "Rolled back to images -$TARGET"
  exit 0
fi

ROLLBACK=()
for svc in "${SERVICES[@]}"; do
  if D image inspect "$(image_of "$svc"):previous" >/dev/null 2>&1; then
    ROLLBACK+=("$svc")
  elif is_ai_service "$svc"; then  # AI profile turned on in this release: nothing older to go back to
    echo "note: no :previous image for $svc; keeping the current one"
  else
    die "no :previous image for $svc"
  fi
done

say "Re-tagging :previous as :latest"
for svc in "${ROLLBACK[@]}"; do
  D image tag "$(image_of "$svc"):previous" "$(image_of "$svc"):latest"
done

say "Restarting without building"
C up -d --no-build --force-recreate "${ROLLBACK[@]}"
wait_healthy "${HEALTH_TIMEOUT:-240}" || die "previous release is not healthy either: check  docker compose -p $PROJECT logs"
smoke "http://127.0.0.1" || echo "warning: smoke test through Nginx failed" >&2
say "Rolled back"
