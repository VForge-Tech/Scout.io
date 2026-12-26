import re

import sqlalchemy
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.knowledge.connectors.base import BaseKnowledgeConnector, ConnectorConfig
from app.core.knowledge.connectors.registry import ConnectorRegistry
from app.core.net import OutboundError, resolve_public

MAX_ROWS = 10_000
TIMEOUT_SECONDS = 30
_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


def check_query(query: str) -> str:
    """One SELECT or WITH statement. A help for honest mistakes: the read-only
    transaction and the database user's rights are what limits a query."""
    query = query.strip().rstrip(";").rstrip()
    if not re.match(r"(select|with)\b", query, re.IGNORECASE):
        raise OutboundError("The query must start with SELECT or WITH")
    if ";" in query:
        raise OutboundError("Only one statement is allowed, without semicolons")
    return query


def connection_options(uri: str) -> tuple[URL, dict]:
    """Our driver and options with the tenant's host, user and database.

    Options in the URI are dropped, except sslmode: some of them can point the
    driver at another host or at files on this machine.
    """
    try:
        given = make_url(uri)
        backend = given.get_backend_name()
        port = given.port
    except (ArgumentError, ValueError) as exc:
        raise OutboundError("The database address is not valid") from exc
    if backend in ("postgres", "postgresql"):
        port = port or 5432
        address = resolve_public(given.host or "", port)[0]
        options = {
            "hostaddr": address,
            "connect_timeout": 10,
            "options": f"-c statement_timeout={TIMEOUT_SECONDS * 1000} "
            "-c default_transaction_read_only=on",
        }
        ssl_mode = given.query.get("sslmode")
        if ssl_mode:
            if ssl_mode not in _SSL_MODES:
                raise OutboundError("Unknown sslmode")
            options["sslmode"] = ssl_mode
        driver, host = "postgresql+psycopg2", given.host
    elif backend in ("mysql", "mariadb"):
        port = port or 3306
        host = resolve_public(given.host or "", port)[0]
        options = {
            "connect_timeout": 10,
            "read_timeout": TIMEOUT_SECONDS,
            "local_infile": False,
            "init_command": "SET SESSION TRANSACTION READ ONLY",
        }
        driver = "mysql+pymysql"
    else:
        raise OutboundError("Only PostgreSQL and MySQL databases are supported")
    url = URL.create(driver, given.username, given.password, host, port, given.database)
    return url, options


class SQLConnector(BaseKnowledgeConnector):
    connector_type = "sql"

    def validate(self, config: ConnectorConfig) -> bool:
        return bool(config.config.get("query")) and bool(config.uri)

    def sync(self, config: ConnectorConfig) -> list[tuple[str, dict]]:
        query = check_query(str(config.config.get("query") or ""))
        try:
            limit = min(max(int(config.config.get("limit") or 1000), 1), MAX_ROWS)
        except (TypeError, ValueError) as exc:
            raise OutboundError("The row limit must be a number") from exc
        url, options = connection_options(config.uri)
        engine = sqlalchemy.create_engine(
            url, connect_args=options, poolclass=sqlalchemy.pool.NullPool
        )
        with engine.connect() as connection:
            connection = connection.execution_options(stream_results=True, no_parameters=True)
            rows = connection.exec_driver_sql(query).fetchmany(limit)
            return [(" | ".join(str(value) for value in row), {}) for row in rows]


ConnectorRegistry.register("sql", SQLConnector)
