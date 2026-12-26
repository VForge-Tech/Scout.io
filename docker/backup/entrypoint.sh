#!/usr/bin/env bash
# Without a command: back up on CRON_SCHEDULE and serve the result to Prometheus on
# port 9100. With one (/scripts/restore.sh ...): run only that.
set -euo pipefail
if [ "$#" -gt 0 ]; then exec "$@"; fi

# shellcheck source=docker/backup/lib.sh
. /scripts/lib.sh

latest="$(latest_stamp)"
age=999999999
if [ -n "$latest" ]; then
  since="$(stamp_seconds "$latest")"
  age=$(($(date +%s) - since))
  write_metrics "$since" 0 0
  log "the newest backup is $latest"
else
  write_metrics 0 0 0
  log "there is no backup yet"
fi
python3 -m http.server 9100 --directory "$METRICS_DIR" >/dev/null 2>&1 &

# Catches up after the container was down at the usual time.
if [ "${BACKUP_ON_START:-auto}" = true ] ||
  { [ "${BACKUP_ON_START:-auto}" = auto ] && [ "$age" -gt 90000 ]; }; then
  /scripts/backup.sh || true  # logged, and in the metrics
fi

# BusyBox crontabs have no column for the user. Output goes to the container log.
echo "${CRON_SCHEDULE:-0 3 * * *} /scripts/backup.sh >/proc/1/fd/1 2>&1" >/etc/crontabs/root
log "next backups: ${CRON_SCHEDULE:-0 3 * * *} UTC"
exec crond -f -l 8
