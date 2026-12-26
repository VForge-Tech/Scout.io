# Staging Environment & Deploy

This document covers the staging environment for Scout.io and the end-to-end deploy
process, including how to reset staging data to a known-good seed state.

## Purpose

Staging mirrors production (prod compose + GHCR images) but runs **fully self-contained**
so it never touches production data or secrets:

- Its own **Postgres** (database `scout_staging`), **Redis**, and **Qdrant** instances with
  separate volumes (`staging_*`).
- Optionally its own **Vault** instance with a separate volume; the backend runs with
  `DEPLOYMENT_ENV=staging`, reads `secret/scout-io/staging/*` when Vault answers and the
  environment otherwise.
- A **staging-only subdomain** (`staging.scout.io` by default) in the nginx config.
- Staging/test **Razorpay keys** via the staging Vault (never production keys).
- Staging host ports default to `8080`/`8443` (HTTP/HTTPS) so staging can run alongside
  production on the same host without clashing on `80`/`443`. Override via
  `STAGING_HTTP_PORT` / `STAGING_HTTPS_PORT` if a dedicated host is used.

## Architecture

`docker/docker-compose.staging.yml` defines:

| Service | Notes |
| --- | --- |
| `vault` | Optional, profile `vault`. Has to be initialised and unsealed by hand |
| `postgres` | `scout_staging` DB, `staging_postgres_data` volume |
| `redis` | `staging_redis_data` volume |
| `qdrant` | `staging_qdrant_data` volume |
| `backend` | `DEPLOYMENT_ENV=staging`, GHCR image by default, Vault + env fallbacks |
| `frontend` | GHCR image, built with staging API/WS URLs |
| `backup` | Profile `backup`; see [backup and recovery](disaster-recovery.md) |
| `nginx` | `nginx.staging.conf`, staging subdomain, TLS certs from `./nginx/ssl` |
| `rabbitmq` | Job broker, `staging_rabbitmq_data` volume; set `RABBITMQ_PASSWORD` |
| `celery_worker` / `celery_jobs_worker` | Ingestion, and all other jobs (GHCR backend image) |

Before phase 3 there were `celery_billing_worker`, `celery_beat` and
`celery_billing_beat`; `docker compose up -d --remove-orphans` stops them.

The compose file supports `build:` (source) and `image:` (GHCR). `docker compose up -d`
builds from source by default; `docker compose pull && docker compose up -d` uses the
pushed GHCR images (this is what the CI deploy step will do).

## Deploy process

### 1. Provision the host

A single Docker host (VM or dedicated box) with Docker + Compose v2. DNS for
`staging.scout.io` points at the host.

### 2. Checkout / copy the repo

```bash
git clone <repo> scout-io && cd scout-io/docker
```

### 3. Configure environment

Create `docker/.env` (compose reads it automatically) with staging values:

```bash
# Data
STAGING_POSTGRES_USER=scout
STAGING_POSTGRES_PASSWORD=<strong-staging-password>
STAGING_POSTGRES_DB=scout_staging

STAGING_APP_DB_PASSWORD=<another one>
STAGING_JWT_SECRET=<openssl rand -base64 32>
RABBITMQ_PASSWORD=<another one>

# Ports (defaults shown)
STAGING_HTTP_PORT=8080
STAGING_HTTPS_PORT=8443
```

The images come from `ghcr.io/vforge-tech/scout.io`; set `IMAGE_NAMESPACE` for another
repository. `scripts/deploy.sh` keeps `IMAGE_TAG` in this file. The dashboard calls the API on
its own address.

### 4. TLS certificates

Place staging cert/key at `docker/nginx/ssl/cert.pem` and `docker/nginx/ssl/key.pem`
(use a real cert for the staging subdomain, or a self-signed/Let's Encrypt cert for
testing). The nginx container mounts this directory read-only.

### 5. Provision staging Vault secrets (optional but recommended)

The backend reads secrets from Vault path `secret/scout-io/staging/<key>` first, then
falls back to the env vars baked into the compose file. To use Vault (required for
Razorpay test keys), exec into the vault container and write the secrets:

```bash
docker compose -f docker-compose.staging.yml --profile vault up -d vault
docker compose -f docker-compose.staging.yml exec vault sh
vault operator init    # once; keep the keys and the token
vault operator unseal  # three times, and after every restart
vault login
vault secrets enable -path=secret kv-v2
vault kv put secret/scout-io/staging/razorpay_key_id value=rzp_test_xxx
vault kv put secret/scout-io/staging/razorpay_key_secret value=...
vault kv put secret/scout-io/staging/razorpay_webhook_secret value=...
```

When Vault is healthy, the env-var fallbacks are ignored for secrets that exist in
Vault, so staging never falls through to production credentials.

### 6. Deploy and go back

<a id="deploy-and-go-back"></a>

```bash
export COMPOSE_FILE=docker/docker-compose.staging.yml
docker compose up -d --wait      # the first time
scripts/deploy.sh <commit>       # afterwards; the images are tagged with the commit
```

`deploy.sh` pulls the images, replaces the API, the workers and the dashboard, and waits
until `/health/ready` answers. When it does not within `DEPLOY_TIMEOUT` seconds (300), the
release before starts again and the command fails. With one copy of the API there are some
seconds without answers; `docker compose up -d --scale backend=2` limits that to the request in
progress for a copy that dies, not for a deployment, which replaces all of them. The same script deploys production
(`COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.prod.yml`).

### 7. Migrations

They run when the API starts. By hand:

```bash
docker compose -f docker-compose.staging.yml exec backend python scripts/migrate.py
```

## Reset / seed staging data

Staging is disposable — reset it to a known-good seed state whenever a repeatable test
is needed:

```bash
# Wipe ALL staging data (postgres, redis, qdrant, vault volumes)
cd docker
docker compose -f docker-compose.staging.yml down -v --remove-orphans

# Bring the stack back up (fresh volumes)
docker compose -f docker-compose.staging.yml up -d

# Run migrations
docker compose -f docker-compose.staging.yml exec backend python scripts/migrate.py

# Seed a baseline org + admin user (see scripts/seed_test_data.py)
cd ..
python scripts/seed_test_data.py   # or: docker compose exec backend python scripts/seed_test_data.py
```

The `-v` flag deletes the `staging_*` volumes so every reset starts from a blank
Postgres/Redis/Qdrant/Vault — identical to the first deploy.

## CI/CD wiring

- `.github/workflows/build.yml` builds and pushes `backend`, `frontend`, and `widget`
  images to GHCR on merge to `main` (tagged with the commit SHA + `latest`).
- `drill.yml` starts this Compose file on a machine of GitHub and runs the restore, rollback
  and failover drills.
- Nothing deploys by itself. There is no host yet; `scripts/deploy.sh` is what such a workflow
  would run on it.

## Isolation guarantees

- All data volumes are prefixed `staging_*`; production uses `postgres_data`,
  `redis_data`, `qdrant_data`, `vault_data`, `vault_logs`.
- Backend runs `DEPLOYMENT_ENV=staging` — secret manager resolves
  `secret/scout-io/staging/*`, never `production`.
- Separate Postgres DB (`scout_staging`), separate Redis/Qdrant/Vault instances.
- Separate nginx virtual host (`staging.scout.io`) and separate host ports.
- Razorpay test keys only; the `BILLING_ENABLED=true` flag exercises billing against
  Razorpay's sandbox, not live accounts.
---

## CI/CD (merged)

> The following section was merged from `docs/CI-CD.md`.

# CI/CD

## Overview

| Workflow | Trigger | Purpose |
| --- | --- | --- |
| `.github/workflows/ci.yml` | Every pull request and every push to `main` | Backend tests on SQLite and on PostgreSQL with pgvector, one migration head, frontend and widget tests, type checks and builds, compose validation and a backend image build, dependency audits and a secret scan of new commits. |
| `.github/workflows/build.yml` | Push to `main` (after merge) | Build and push `backend`, `frontend`, and `widget` images to GitHub Container Registry (GHCR), tagged with the commit SHA and `latest`. |
| `.github/workflows/drill.yml` | Pull requests that touch Docker, migrations or its scripts; every three months; by hand | Restore, rollback and failover drills on the staging Compose file. |

`ci.yml` also tests the alert rules, checks the shell scripts and scans the backend image for
known vulnerabilities; a critical one that an update would fix stops it. The published images
carry a list of their contents (SBOM) and where they were built:
`docker buildx imagetools inspect <image> --format '{{ json .SBOM }}'`.

## Required status checks on `main` (branch protection)

Untested code must not merge to `main`. Configure branch protection on the `main` branch:

1. GitHub repo **Settings → Branches → Add branch protection rule**.
2. Branch name pattern: `main`.
3. Enable **Require a pull request before merging** (recommended: 1 review).
4. Enable **Require status checks to pass before merging**.
5. In the status check search box, add the checks produced by `ci.yml`:
   - `Backend (pytest + syntax)`
   - `Frontend (vitest + typecheck)`
   - `Widget (vitest + typecheck)`
   - `Backend (PostgreSQL)`
   - `Compose files and backend image`
   - `Dependency audit and secret scan`
6. Enable **Do not allow bypassing the above settings**.
7. Optionally enable **Require branches to be up to date before merging** so a new
   commit on `main` forces a re-run before the PR can merge.

Until this rule is enabled, use the GitHub UI **Settings → Branches** for the `main`
branch and add these checks as required status checks. CI must be green before any
merge, and `build.yml` will only run on `main` after a merged, tested PR.

## Secrets

- No secrets are required for `ci.yml` or `build.yml` (GHCR login uses the built-in
  `GITHUB_TOKEN` with `packages: write`).
- Staging/production deploys (future) will need `STAGING_HOST`, `STAGING_SSH_USER`,
  `STAGING_SSH_KEY`, and `STAGING_VAULT_TOKEN` configured as repository secrets.

## Production

Nothing deploys to production by itself. Before the first start:

1. `docker/.env`: `POSTGRES_PASSWORD`, `RABBITMQ_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`,
   `VAULT_TOKEN`, the `S3_` values of the [backup](disaster-recovery.md) and
   `SLACK_WEBHOOK_URL`. Compose stops when one of the first three is missing.
2. `docker compose up -d vault`, then initialise and unseal it and store the secrets
   ([security](security-and-compliance.md)). Production reads secrets only from Vault. The rest does
   not start while Vault is sealed, which it is after every restart of its container.
3. Certificates in `docker/nginx/ssl/`.
4. `docker compose up -d --wait`.

Only nginx listens on the outside. Grafana (3001), Prometheus (9090), Loki (3100) and
Alertmanager (9093) listen on the machine itself; reach them with
`ssh -L 3001:localhost:3001 <host>`. The drills use the staging file; this one was only checked
for being valid.
