# Settings and helpers of backup.sh and restore.sh. Sourced, not run.
# shellcheck shell=bash

: "${S3_BUCKET:?S3_BUCKET is required}"
: "${S3_ACCESS_KEY:?S3_ACCESS_KEY is required}"
: "${S3_SECRET_KEY:?S3_SECRET_KEY is required}"
: "${POSTGRES_DB:=scout}"
: "${QDRANT_COLLECTION:=scout_knowledge}"
: "${S3_PREFIX:=scout-backups}"
: "${BACKUP_DIR:=/backup}"
: "${METRICS_DIR:=/metrics}"
UPLOADS_DIR="${UPLOADS_DIR-/uploads}"  # empty: there are none
QDRANT_URL="${QDRANT_URL-}"            # empty: the vectors are in PostgreSQL

export AWS_ACCESS_KEY_ID="$S3_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$S3_SECRET_KEY"
export AWS_DEFAULT_REGION="${S3_REGION:-us-east-1}"
export PGHOST="${POSTGRES_HOST:-postgres}" PGPORT="${POSTGRES_PORT:-5432}"
export PGUSER="${POSTGRES_USER:-scout}" PGPASSWORD="${POSTGRES_PASSWORD:-changeme}"

BUCKET="s3://${S3_BUCKET}/${S3_PREFIX}"
STAMP_PATTERN='^[0-9]{8}T[0-9]{6}Z$'
# Written last, so a folder without it is a backup that did not finish.
SUMS=SHA256SUMS

log() { echo "[$(date -u +%FT%TZ)] $*"; }

s3() {
  if [ -n "${S3_ENDPOINT:-}" ]; then
    aws --endpoint-url "$S3_ENDPOINT" s3 "$@"
  else
    aws s3 "$@"
  fi
}

qdrant() { curl -sSf -m 1800 ${QDRANT_API_KEY:+-H "api-key: $QDRANT_API_KEY"} "$@"; }

# list_stamps daily|weekly: names of the folders, oldest first.
# "aws s3 ls" fails on an empty folder too, without a message; other errors are shown.
list_stamps() {
  s3 ls "$BUCKET/$1/" | awk '$1 == "PRE" {sub("/$", "", $2); print $2}' |
    grep -E "$STAMP_PATTERN" | sort || true
}

is_complete() { s3 ls "$BUCKET/$1/$2/$SUMS" >/dev/null 2>&1; }

# The newest finished daily backup; nothing when there is none.
latest_stamp() {
  local stamp
  for stamp in $(list_stamps daily | sort -r); do
    if is_complete daily "$stamp"; then
      echo "$stamp"
      return
    fi
  done
}

# 20260815T030000Z -> seconds since 1970
stamp_seconds() {
  python3 -c 'import calendar,sys,time
print(calendar.timegm(time.strptime(sys.argv[1], "%Y%m%dT%H%M%SZ")))' "$1"
}

# Prometheus reads this file through the web server of entrypoint.sh.
write_metrics() {
  local success="$1" failed="$2" bytes="$3"
  mkdir -p "$METRICS_DIR"
  {
    echo "# HELP scout_backup_last_success_timestamp_seconds When the newest finished backup was started"
    echo "# TYPE scout_backup_last_success_timestamp_seconds gauge"
    echo "scout_backup_last_success_timestamp_seconds $success"
    echo "# HELP scout_backup_last_attempt_failed 1 when the newest attempt failed"
    echo "# TYPE scout_backup_last_attempt_failed gauge"
    echo "scout_backup_last_attempt_failed $failed"
    echo "# HELP scout_backup_size_bytes Size of the newest finished backup, 0 when not known"
    echo "# TYPE scout_backup_size_bytes gauge"
    echo "scout_backup_size_bytes $bytes"
  } >"$METRICS_DIR/metrics.new"
  mv "$METRICS_DIR/metrics.new" "$METRICS_DIR/metrics"
}
