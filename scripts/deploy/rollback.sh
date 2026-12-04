#!/usr/bin/env bash
# Go back to the images that were running before the last deploy.sh (tagged :previous).
#
#   bash scripts/deploy/rollback.sh
#
# Data is not touched: CoverWise schema changes are additive (new tables only), so older images keep working
# with newer databases. To return data to an earlier point as well, use restore.sh with a backup.
source "$(dirname "$0")/lib.sh"

for svc in "${SERVICES[@]}"; do
  D image inspect "$(image_of "$svc"):previous" >/dev/null 2>&1 || die "no :previous image for $svc"
done

say "Re-tagging :previous as :latest"
for svc in "${SERVICES[@]}"; do
  D image tag "$(image_of "$svc"):previous" "$(image_of "$svc"):latest"
done

say "Restarting without building"
C up -d --no-build --force-recreate "${SERVICES[@]}"
wait_healthy 240 || die "previous release is not healthy either: check  docker compose -p $PROJECT logs"
smoke "http://127.0.0.1" || echo "warning: smoke test through Nginx failed" >&2
say "Rolled back"
