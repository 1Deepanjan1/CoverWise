#!/usr/bin/env bash
# Restore databases and uploaded documents from a backup made by backup.sh. Replaces current data.
#
#   bash scripts/deploy/restore.sh backups/20261204T101500Z --yes
#
# Without --yes it only verifies the backup and shows what would be replaced.
source "$(dirname "$0")/lib.sh"

SRC="${1:-}"
[[ -d "$SRC" ]] || die "usage: $0 <backup directory> [--yes]"
CONFIRM="${2:-}"

say "Verifying $SRC"
(cd "$SRC" && sha256sum --check --quiet SHA256SUMS) || die "checksum mismatch: backup is incomplete or altered"
for db in "${DATABASES[@]}"; do [[ -s "$SRC/$db.dump" ]] || die "missing $db.dump"; done
echo "backup ok (release $(cat "$SRC/release.txt" 2>/dev/null || echo unknown))"

if [[ "$CONFIRM" != "--yes" ]]; then
  echo "Dry run. This would replace all ${#DATABASES[@]} service databases and the ${FILE_VOLUMES[*]} volumes."
  echo "Re-run with --yes to restore (take a fresh backup first: bash scripts/deploy/backup.sh)."
  exit 0
fi

say "Stopping application containers (PostgreSQL stays up)"
C stop "${SERVICES[@]}"

say "Databases"
for db in "${DATABASES[@]}"; do
  C exec -T postgres pg_restore -U postgres --clean --if-exists --no-owner --role="cw_$db" \
    -d "coverwise_$db" < "$SRC/$db.dump"
  echo "  coverwise_$db restored"
done

say "Uploaded documents"
for vol in "${FILE_VOLUMES[@]}"; do
  [[ -f "$SRC/$vol.tgz" ]] || continue
  D run --rm -v "${PROJECT}_$vol:/data" -v "$(cd "$SRC" && pwd):/backup:ro" alpine \
    sh -c "find /data -mindepth 1 -delete && tar xzf /backup/$vol.tgz -C /data && chown -R 10001 /data"
  echo "  $vol restored"
done

say "Starting"
C up -d --no-build
wait_healthy 240 || die "stack did not become healthy after restore"
smoke || die "smoke test failed after restore"
