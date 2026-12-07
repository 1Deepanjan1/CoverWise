#!/usr/bin/env bash
# Back up every service database (pg_dump per database) and the uploaded document volumes.
# With the AI profile on, also the knowledge databases (embeddings, chunks, conversation history, document
# metadata) and the policy-PDF and AI-usage volumes.
#
#   bash scripts/deploy/backup.sh            # -> backups/<UTC timestamp>/
#
# Keeps the newest $KEEP_BACKUPS backups (default 7). Backups contain personal data (fictional in the demo, but
# treat them as real): the directory is created mode 700 and should never leave the VM unencrypted.
source "$(dirname "$0")/lib.sh"

running || die "the $PROJECT stack is not running; nothing to back up"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="$BACKUP_DIR/$STAMP"
umask 077
mkdir -p "$DEST"

say "Databases"
for db in "${DATABASES[@]}"; do
  C exec -T postgres pg_dump -U postgres --format=custom "coverwise_$db" > "$DEST/$db.dump"
  echo "  coverwise_$db: $(du -h "$DEST/$db.dump" | cut -f1)"
done
C exec -T postgres pg_dumpall -U postgres --globals-only > "$DEST/globals.sql"

if ai_enabled; then
  say "Knowledge databases (AI profile)"
  for entry in "${KNOWLEDGE_DATABASES[@]}"; do
    db="${entry%%:*}"
    C exec -T knowledge-db pg_dump -U postgres --format=custom "coverwise_$db" > "$DEST/knowledge-$db.dump"
    echo "  coverwise_$db: $(du -h "$DEST/knowledge-$db.dump" | cut -f1)"
  done
  C exec -T knowledge-db pg_dumpall -U postgres --globals-only > "$DEST/knowledge-globals.sql"
fi

say "Uploaded documents"
for vol in "${FILE_VOLUMES[@]}"; do
  if D volume inspect "${PROJECT}_$vol" >/dev/null 2>&1; then
    D run --rm -v "${PROJECT}_$vol:/data:ro" -v "$DEST:/backup" alpine tar czf "/backup/$vol.tgz" -C /data .
    echo "  $vol: $(du -h "$DEST/$vol.tgz" | cut -f1)"
  fi
done

git rev-parse HEAD > "$DEST/release.txt" 2>/dev/null || cat .release 2>/dev/null > "$DEST/release.txt" || true
if hub_mode; then echo "images $DOCKERHUB_REPO:<service>-$(env_get IMAGE_TAG)" >> "$DEST/release.txt"; fi
(cd "$DEST" && sha256sum ./* > SHA256SUMS)
echo "Backup written to $DEST"

say "Pruning (keeping $KEEP_BACKUPS)"
ls -1dt "$BACKUP_DIR"/*/ 2>/dev/null | tail -n +"$((KEEP_BACKUPS + 1))" | while read -r old; do
  rm -rf -- "$old"
  echo "  removed $old"
done
