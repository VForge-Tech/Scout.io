#!/usr/bin/env bash
# One backup: PostgreSQL, the Qdrant collection and uploaded files, to S3 storage.
# Daily ones are kept 30 days. Sunday's is also kept as a weekly one for 90 days.
set -euo pipefail
. "$(dirname "$0")/lib.sh"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
work="$BACKUP_DIR/backup-$stamp"
finished=no

finish() {
  rm -rf "$work"
  if [ "$finished" = no ]; then
    log "backup FAILED"
    previous="$(latest_stamp || true)"
    write_metrics "$([ -n "$previous" ] && stamp_seconds "$previous" || echo 0)" 1 0
  fi
}
trap finish EXIT

# A long backup must not meet the next one.
exec 9>"$BACKUP_DIR/lock"
if ! flock -n 9; then
  finished=other
  log "another backup is running"
  exit 0
fi

log "backup $stamp started"
mkdir -p "$work"

# The role needs to be a superuser or have BYPASSRLS. pg_dump stops otherwise
# instead of leaving out the rows that row-level security hides from it.
pg_dump -d "$POSTGRES_DB" -Fc --no-owner --no-privileges -f "$work/postgres.dump"

if [ -n "$QDRANT_URL" ]; then
  collection="$QDRANT_URL/collections/$QDRANT_COLLECTION"
  status="$(curl -s -m 60 -o /dev/null -w '%{http_code}' \
    ${QDRANT_API_KEY:+-H "api-key: $QDRANT_API_KEY"} "$collection")"
  if [ "$status" = 404 ]; then
    log "Qdrant has no collection yet"
  else
    name="$(qdrant -X POST "$collection/snapshots?wait=true" |
      python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["name"])')"
    qdrant "$collection/snapshots/$name" -o "$work/qdrant.snapshot"
    # Otherwise the server keeps one more copy of the collection every night.
    qdrant -X DELETE "$collection/snapshots/$name?wait=true" >/dev/null
  fi
fi

# After the database, so that every file it mentions is there.
if [ -n "$UPLOADS_DIR" ] && [ -d "$UPLOADS_DIR" ]; then
  tar -czf "$work/uploads.tar.gz" -C "$UPLOADS_DIR" .
fi

(cd "$work" && sha256sum -- * >"$BACKUP_DIR/$SUMS.$stamp" && mv "$BACKUP_DIR/$SUMS.$stamp" "$SUMS")
bytes="$(cat "$work"/* | wc -c | tr -d ' ')"

upload_to() {
  s3 cp "$work/" "$BUCKET/$1/$stamp/" --recursive --exclude "$SUMS" --only-show-errors
  s3 cp "$work/$SUMS" "$BUCKET/$1/$stamp/$SUMS" --only-show-errors
}

upload_to daily
if [ "$(date -u +%u)" = 7 ]; then upload_to weekly; fi
finished=yes
write_metrics "$(stamp_seconds "$stamp")" 0 "$bytes"
log "backup $stamp finished, $bytes bytes"

prune() {
  local oldest
  oldest="$(python3 -c 'import sys,time
print(time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() - int(sys.argv[1]) * 86400)))' "$2")"
  list_stamps "$1" | while read -r old; do
    if [[ "$old" < "$oldest" ]]; then
      log "deleting $1/$old"
      s3 rm "$BUCKET/$1/$old/" --recursive --only-show-errors
    fi
  done
}
prune daily "${KEEP_DAILY_DAYS:-30}"
prune weekly "${KEEP_WEEKLY_DAYS:-90}"
