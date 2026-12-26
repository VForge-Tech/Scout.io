"""The least-privileged role the application connects with."""

import logging

from psycopg2 import sql
from sqlalchemy import text
from sqlalchemy.engine import Connection, make_url

logger = logging.getLogger(__name__)


def _run(connection: Connection, statement: sql.Composed) -> None:
    raw = connection.connection.driver_connection
    connection.exec_driver_sql(statement.as_string(raw))


def ensure_app_role(connection: Connection, app_url: str) -> bool:
    """Create the role named in ``app_url`` if missing and grant it table access.

    Returns False when the application uses the migration role itself.
    """
    url = make_url(app_url)
    owner = connection.execute(text("SELECT current_user")).scalar()
    if not url.username or url.username == owner:
        return False
    role = sql.Identifier(url.username)
    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": url.username}
    ).scalar()
    if not exists:
        _run(
            connection,
            sql.SQL("CREATE ROLE {} LOGIN NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                role, sql.Literal(url.password or "")
            ),
        )
        logger.info("Created the application role")
    for grant in (
        "GRANT USAGE ON SCHEMA public TO {}",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}",
        "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}",
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}",
        "REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {}",
    ):
        _run(connection, sql.SQL(grant).format(role))
    return True
