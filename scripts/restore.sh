#!/usr/bin/env bash
# Restore a Compose installation from its backup.
#
#   scripts/restore.sh [--yes] [TIMESTAMP]    default: the newest finished backup
#   scripts/restore.sh --list
#
# The backup is downloaded, checked and loaded next to the live database while the
# application keeps running. Only then the application stops, the databases change places
# and it starts again. What was live stays as a database of another name.
#
# Which installation: COMPOSE_FILE, COMPOSE_PROFILES and COMPOSE_PROJECT_NAME, as for
# docker compose itself. See docs/operations/disaster-recovery.md.
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PATH_SEPARATOR=:
export COMPOSE_FILE="${COMPOSE_FILE:-docker/docker-compose.yml:docker/docker-compose.prod.yml}"
export COMPOSE_PROFILES="${COMPOSE_PROFILES:-full}"
APP=(backend celery_worker celery_jobs_worker)

yes=no
stamp=""
for argument in "$@"; do
  case "$argument" in
    --yes) yes=yes ;;
    --list) exec docker compose run --rm --no-deps backup /scripts/restore.sh list ;;
    -*)
      sed -n '2,14p' "$0" >&2
      exit 2
      ;;
    *) stamp="$argument" ;;
  esac
done
restore() { docker compose run --rm --no-deps backup /scripts/restore.sh "$@"; }

docker compose up -d --wait postgres qdrant
restore prepare "$stamp"

if [ "$yes" != yes ]; then
  read -r -p "Replace the live data of $(docker compose config --format json |
    sed -n 's/^  "name": "\(.*\)",$/\1/p') with this backup? Type yes: " answer
  if [ "$answer" != yes ]; then
    echo "Nothing was changed."
    exit 1
  fi
fi

docker compose stop "${APP[@]}"
restore swap
# Starting the API runs the migrations and gives the application role its access.
docker compose up -d --wait --wait-timeout 300 backend
docker compose up -d
echo "Restored. The previous database is still there; docs/operations/disaster-recovery.md says how to drop it."
