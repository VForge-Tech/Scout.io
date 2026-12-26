#!/usr/bin/env bash
# Restore a backup next to the live data, then put it in its place.
#
#   restore.sh list                       finished backups, oldest first
#   restore.sh prepare [TIMESTAMP]        download, check and load it; default: the newest.
#                                         The live data is not touched.
#   restore.sh swap                       use what was prepared. Stop the application first.
#
# scripts/restore.sh does all of it around a Compose installation. The database that was
# live is renamed, not deleted, so a wrong swap can be undone.
set -euo pipefail
. "$(dirname "$0")/lib.sh"

prepared="$BACKUP_DIR/prepared"
restored="${POSTGRES_DB}_restored"

admin() { psql -X -v ON_ERROR_STOP=1 -d postgres -Atq "$@"; }
exists() {
  [ "$(admin -v name="$1" <<<"SELECT count(*) FROM pg_database WHERE datname = :'name'")" = 1 ]
}

prepare() {
  local stamp="${1:-}" kind=daily
  if [ -z "$stamp" ]; then stamp="$(latest_stamp)"; fi
  if [ -z "$stamp" ]; then
    echo "There is no finished backup in $BUCKET" >&2
    exit 1
  fi
  if ! is_complete daily "$stamp"; then kind=weekly; fi
  if ! is_complete "$kind" "$stamp"; then
    echo "Backup $stamp does not exist or did not finish" >&2
    exit 1
  fi

  log "downloading $kind/$stamp"
  rm -rf "$prepared"
  mkdir -p "$prepared"
  s3 cp "$BUCKET/$kind/$stamp/" "$prepared/" --recursive --only-show-errors
  (cd "$prepared" && sha256sum -c "$SUMS")

  log "loading it into the database $restored"
  admin -v name="$restored" <<<'DROP DATABASE IF EXISTS :"name"'
  admin -v name="$restored" <<<'CREATE DATABASE :"name" TEMPLATE template0'
  pg_restore -d "$restored" --no-owner --no-privileges --exit-on-error "$prepared/postgres.dump"
  psql -X -v ON_ERROR_STOP=1 -d "$restored" -Atqc "ANALYZE"
  psql -X -v ON_ERROR_STOP=1 -d "$restored" -Atqc "
    SELECT 'restored: ' || (SELECT count(*) FROM organizations) || ' organizations, '
        || (SELECT count(*) FROM users) || ' users, '
        || (SELECT count(*) FROM messages) || ' messages, schema '
        || (SELECT version_num FROM alembic_version)"
  echo "$stamp" >"$prepared/ready"
  log "backup $stamp is ready"
}

swap() {
  if [ ! -f "$prepared/ready" ] || ! exists "$restored"; then
    echo "Nothing is prepared; run 'restore.sh prepare' first" >&2
    exit 1
  fi
  local stamp now previous
  stamp="$(cat "$prepared/ready")"
  now="$(date -u +%Y%m%dt%H%M%Sz)"
  previous="${POSTGRES_DB}_before_$now"

  # The vectors first: if this fails, the live database is still the old one.
  if [ -n "$QDRANT_URL" ] && [ -f "$prepared/qdrant.snapshot" ]; then
    log "restoring the Qdrant collection"
    qdrant -X POST -F "snapshot=@$prepared/qdrant.snapshot" \
      "$QDRANT_URL/collections/$QDRANT_COLLECTION/snapshots/upload?priority=snapshot&wait=true" \
      >/dev/null
  fi
  if [ -n "$UPLOADS_DIR" ] && [ -f "$prepared/uploads.tar.gz" ]; then
    log "restoring uploaded files"
    # Newer files stay; they have names of their own.
    mkdir -p "$UPLOADS_DIR"
    tar -xzf "$prepared/uploads.tar.gz" -C "$UPLOADS_DIR"
  fi

  if exists "$POSTGRES_DB"; then
    admin -v name="$POSTGRES_DB" >/dev/null <<<"
      SELECT pg_terminate_backend(pid) FROM pg_stat_activity
      WHERE datname = :'name' AND pid <> pg_backend_pid()"
    admin -v old="$POSTGRES_DB" -v new="$previous" <<<'ALTER DATABASE :"old" RENAME TO :"new"'
    log "the previous database is now $previous; drop it when it is no longer needed"
  fi
  if ! admin -v old="$restored" -v new="$POSTGRES_DB" <<<'ALTER DATABASE :"old" RENAME TO :"new"'; then
    if exists "$previous"; then
      admin -v old="$previous" -v new="$POSTGRES_DB" <<<'ALTER DATABASE :"old" RENAME TO :"new"'
    fi
    exit 1
  fi
  rm -rf "$prepared"
  log "backup $stamp is live. Run scripts/migrate.py: it gives the application role its access"
}

case "${1:-}" in
  list)
    for kind in weekly daily; do
      for stamp in $(list_stamps "$kind"); do
        if is_complete "$kind" "$stamp"; then echo "$kind $stamp"; fi
      done
    done
    ;;
  prepare) prepare "${2:-}" ;;
  swap) swap ;;
  *)
    sed -n '2,11p' "$0" >&2
    exit 2
    ;;
esac
