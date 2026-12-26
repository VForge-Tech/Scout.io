#!/usr/bin/env bash
# Deploy the images of one commit and go back when they do not become ready.
#
#   scripts/deploy.sh TAG          TAG is a commit id that .github/workflows/build.yml built
#   scripts/deploy.sh --local TAG  use images that are already on this machine
#
# Going back is possible because a migration has to work with the release before it
# (rule 4 in AGENTS.md); the database is not turned back. With one copy of the API there
# are some seconds without answers while it is replaced.
#
# Which installation: COMPOSE_FILE, COMPOSE_PROFILES and COMPOSE_PROJECT_NAME.
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PATH_SEPARATOR=:
export COMPOSE_FILE="${COMPOSE_FILE:-docker/docker-compose.yml:docker/docker-compose.prod.yml}"
export COMPOSE_PROFILES="${COMPOSE_PROFILES:-full}"
SERVICES=(backend celery_worker celery_jobs_worker frontend)
TIMEOUT="${DEPLOY_TIMEOUT:-300}"

pull=yes
if [ "${1:-}" = --local ]; then
  pull=no
  shift
fi
tag="${1:?usage: scripts/deploy.sh [--local] TAG}"

start() {
  IMAGE_TAG="$1" docker compose up -d --no-build --wait --wait-timeout "$TIMEOUT" "${SERVICES[@]}"
}

# Compose reads this file, so a later "docker compose up" uses the same release.
remember() {
  local file
  file="$(dirname "${COMPOSE_FILE%%:*}")/.env"
  touch "$file"
  if grep -q '^IMAGE_TAG=' "$file"; then
    sed -i "s|^IMAGE_TAG=.*|IMAGE_TAG=$1|" "$file"
  else
    echo "IMAGE_TAG=$1" >>"$file"
  fi
}

if [ "$pull" = yes ]; then IMAGE_TAG="$tag" docker compose pull "${SERVICES[@]}"; fi

# What runs now, by its content: the tag it was started from may have moved.
previous=no
for service in backend frontend; do
  container="$(docker compose ps -q "$service" | head -1)"
  if [ -n "$container" ]; then
    name="$(IMAGE_TAG=previous docker compose config --format json |
      python3 -c 'import json,sys; print(json.load(sys.stdin)["services"][sys.argv[1]]["image"])' "$service")"
    docker tag "$(docker inspect -f '{{.Image}}' "$container")" "$name"
    previous=yes
  fi
done

if start "$tag"; then
  remember "$tag"
  echo "Deployed $tag."
  exit 0
fi

echo "$tag did not become ready. Last lines of the API:" >&2
docker compose logs --tail 20 backend >&2 || true
if [ "$previous" = no ]; then
  echo "There is no earlier release to go back to." >&2
  exit 1
fi
start previous
remember previous
echo "Went back to the release before it. $tag is NOT deployed." >&2
exit 1
