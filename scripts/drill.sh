#!/usr/bin/env bash
# Lose the data of a throwaway staging installation and get it back; deploy a broken
# release and come back from it; lose one of two copies of the API.
#
#   scripts/drill.sh          build the images, run every drill, remove everything again
#   KEEP=1 scripts/drill.sh   leave the containers running afterwards
#
# Runs in .github/workflows/drill.yml. It uses its own project name and never touches
# another installation, but needs the ports 8080 and 8443.
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PATH_SEPARATOR=: COMPOSE_PROJECT_NAME=scout-drill COMPOSE_PROFILES=backup
export COMPOSE_FILE=docker/docker-compose.staging.yml:docker/docker-compose.drill.yml
export IMAGE_NAMESPACE=scout-drill IMAGE_TAG=drill
report="${GITHUB_STEP_SUMMARY:-/dev/stdout}"
state="$(mktemp -d)"
settings=docker/.env

step() { printf '\n=== %s\n' "$*"; }
row() { echo "| $1 | $2 |" >>"$report"; }
# nginx looks the addresses up every 5 s; a visitor in between sees a 502.
settle() { sleep 7; }
check() { python3 scripts/drill_client.py "$1" "$state/account.json"; }

if [ -e "$settings" ] || [ -e docker/nginx/ssl ]; then
  echo "This checkout has an installation of its own ($settings or docker/nginx/ssl)." >&2
  exit 1
fi

finish() {
  code=$?
  if [ "$code" != 0 ]; then
    docker compose ps -a || true
    docker compose logs --tail 60 || true
    row "Result" "FAILED, see the log"
  fi
  if [ -z "${KEEP:-}" ]; then
    docker compose down -v --remove-orphans >/dev/null 2>&1 || true
    rm -rf docker/nginx/ssl "$settings"
  fi
  rm -rf "$state"
}
trap finish EXIT

mkdir -p docker/nginx/ssl
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=staging.scout.io" \
  -keyout docker/nginx/ssl/key.pem -out docker/nginx/ssl/cert.pem 2>/dev/null

{
  echo "## Drill of $(date -u +%F)"
  echo
  echo "Staging Compose file on one machine, commit $(git rev-parse --short HEAD). Little data, so the times are those of the procedure, not of a real restore."
  echo
  echo "| Step | Result |"
  echo "|---|---|"
} >>"$report"

step "Start"
docker compose build backend frontend backup
docker compose up -d --wait --wait-timeout 300
docker compose exec -T backup sh -c \
  'AWS_ACCESS_KEY_ID=drill AWS_SECRET_ACCESS_KEY=drill AWS_DEFAULT_REGION=us-east-1 aws --endpoint-url http://s3:5000 s3 mb s3://drill-backups'
check create
row "Staging starts from its Compose file; sign-up, upload, indexing and an answer work" "yes"

step "Back up"
docker compose exec -T backup /scripts/backup.sh
docker compose exec -T backend python -c \
  "import urllib.request as u; print(u.urlopen('http://backup:9100/metrics').read().decode())" |
  grep -E '^scout_backup_last_success_timestamp_seconds [1-9]'
check later
row "Backup of PostgreSQL, Qdrant and uploaded files" "finished and visible to Prometheus"

step "Lose everything"
docker compose stop backend celery_worker celery_jobs_worker backup
docker compose rm -sf backend celery_worker celery_jobs_worker backup postgres qdrant
docker volume rm scout-drill_staging_postgres_data scout-drill_staging_qdrant_data \
  scout-drill_staging_uploads scout-drill_staging_backup_work
started=$SECONDS
scripts/restore.sh --yes
row "PostgreSQL, Qdrant and uploads deleted, then \`scripts/restore.sh\`" "back after $((SECONDS - started)) s"
settle
check restored
docker compose exec -T backend sh -c 'test "$(find /data/uploads -type f | wc -l)" -ge 1'
row "Sign-in, chatbot, search in the restored vectors and the uploaded file" "as in the backup"

step "Deploy a broken release"
printf 'FROM ghcr.io/scout-drill/backend:drill\nCMD ["sh", "-c", "echo broken release; exit 1"]\n' |
  docker build -q -t ghcr.io/scout-drill/backend:broken -
docker tag ghcr.io/scout-drill/frontend:drill ghcr.io/scout-drill/frontend:broken
started=$SECONDS
if DEPLOY_TIMEOUT=60 scripts/deploy.sh --local broken; then
  echo "The broken release was accepted" >&2
  exit 1
fi
went_back=$((SECONDS - started))
settle
check restored
row "Release that does not start, then \`scripts/deploy.sh\`" "previous release back after $went_back s"
scripts/deploy.sh --local drill
settle
check restored
row "Working release" "deployed"

step "Lose one of two copies of the API"
docker compose up -d --no-build --wait --scale backend=2 backend
settle
docker kill "$(docker compose ps -q backend | head -1)" >/dev/null
steady="$(check steady | tee /dev/stderr | sed -n 1p)"
row "One of two copies of the API killed, 100 requests right after" "$steady"
