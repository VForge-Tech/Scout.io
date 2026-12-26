# Backup and restore of PostgreSQL, Qdrant and uploaded files.
#
# pg_dump must not be older than the server it reads: build with
# --build-arg POSTGRES_VERSION=17 for a newer server.
ARG POSTGRES_VERSION=16
FROM postgres:${POSTGRES_VERSION}-alpine

RUN apk add --no-cache aws-cli curl python3 tar tzdata

COPY lib.sh backup.sh restore.sh entrypoint.sh /scripts/
RUN chmod +x /scripts/*.sh && mkdir -p /backup /metrics

ENV TZ=UTC
EXPOSE 9100
ENTRYPOINT ["/scripts/entrypoint.sh"]
