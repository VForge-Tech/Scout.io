# Backup and recovery

What to do when data is lost or damaged, and how the backups work. The procedure is run
by [`scripts/drill.sh`](../../scripts/drill.sh) in the
[Drill workflow](../../.github/workflows/drill.yml): on every pull request that touches
it, and every three months. The summary of each run holds the date, the steps and the
time they took.

## Restore

Set which installation is meant, as for any `docker compose` command, and start in the
repository:

```bash
export COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.prod.yml COMPOSE_PROFILES=full
scripts/restore.sh --list          # finished backups, oldest first
scripts/restore.sh                 # the newest one; or add a timestamp from the list
```

The script

1. downloads the backup, checks its checksums and loads it into a second database, while
   the application keeps running. A damaged or unfinished backup ends here and nothing
   has changed.
2. prints how many organizations, users and messages it holds, and asks.
3. stops the API and the workers, restores the Qdrant collection and the uploaded files,
   and gives the databases each other's names.
4. starts the application, which runs migrations newer than the backup and gives the
   application role its access again.

Afterwards look at `https://<host>/health/ready`, sign in and ask a chatbot something. What
was written after the backup is gone; its timestamp says from when. Tell the customers.

**If it was the wrong backup.** The database that was live still exists as
`scout_before_<time>`. Stop the API and the workers, rename the two databases, start again:

```bash
docker compose exec postgres psql -U scout -d postgres \
  -c 'ALTER DATABASE scout RENAME TO scout_wrong' \
  -c 'ALTER DATABASE scout_before_20260815t093000z RENAME TO scout'
```

The Qdrant collection has no such copy. Restore another backup, or sync the sources again.
Drop the old database when you are sure; it takes as much space as the live one.

**On a new machine.** Install Docker, check out the repository, put back `docker/.env`,
`backend/.env`, the certificates and Vault (below), then run the script. It creates empty
databases first.

**Managed PostgreSQL** (Neon and others): their own point-in-time restore is quicker and loses
less. The container works too: set `POSTGRES_HOST` and the owner role, and
`POSTGRES_VERSION` to the server's version when the image is built.

## What is backed up

| | How | Lost without it |
|---|---|---|
| PostgreSQL | `pg_dump` | Everything |
| Qdrant collection | Snapshot | Search, until all sources are synced again |
| Uploaded files | Archive | Syncing uploaded documents again |

**Not backed up: Vault, `docker/.env`, `backend/.env` and certificates.** They hold the keys, so
they do not belong next to the data. Keep them where you keep other secrets. Redis holds
caches and limits; RabbitMQ holds ids of jobs that are also in PostgreSQL.

- Every night at 03:00 UTC (`BACKUP_CRON_SCHEDULE`), and when the container starts and the
  newest backup is older than 25 hours. At worst a day of data is lost.
- Kept 30 days, Sunday's 90 days (`KEEP_DAILY_DAYS`, `KEEP_WEEKLY_DAYS` in the container).
- To any S3 storage: `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`,
  `S3_ENDPOINT` (empty for AWS) in `docker/.env`. Use another provider or account than the
  server's, turn on encryption, and give the key access to this bucket only. The backups hold
  conversations of customers in readable form.
- `<prefix>/daily/20260815T030000Z/` with `SHA256SUMS`, which is written last: a folder
  without it is not used.
- The database role must be a superuser or have `BYPASSRLS`. With another role the backup
  fails, because row-level security would hide rows from it.

One now: `docker compose exec backup /scripts/backup.sh`.

Prometheus alerts when there is no backup from the last 26 hours, also when the backup
container does not run (`BackupMissing`), and when the newest attempt failed
(`BackupFailed`). Before phase 7 (December 2026) the schedule could not work: its crontab line had
a column too many. Do not count on nightly backups from before.

## A bad release

`scripts/deploy.sh <commit>` goes back by itself when the new images do not become ready; see
[deployment](staging-deployment.md#deploy-and-go-back). A release that starts but is wrong:
deploy the commit before it. The database stays as it is, because migrations have to work with
the previous release. A release from before phase 6 cannot check passwords that were set or
used since.

## Drills

| Date | What | Where | Result |
|---|---|---|---|
| 2026-12-26 | Backup, restore and swap of PostgreSQL and uploads; unfinished and damaged backup; role that row-level security limits | Windows laptop, PostgreSQL 16.2, S3 test server, no Qdrant | The data came back; both bad backups and the role were refused and the live database stayed |

Later ones are in the summaries of the Drill workflow. They use little data, so their times
say nothing about a large database. Measure yours: `restore.sh prepare` can run at any
time without touching the live data.

```bash
docker compose run --rm --no-deps backup /scripts/restore.sh prepare
```
