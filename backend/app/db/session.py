"""Database sessions and the tenancy context row-level security reads.

A session belongs to one organization, to the platform (cross-organization), or
to nobody. The choice is kept in ``session.info`` and sent to PostgreSQL at the
start of every transaction, because ``set_config(..., is_local => true)`` lasts
only until the next commit. See docs/decisions/0003-row-level-security.md.
"""

import logging
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


def _pool_options(url: str) -> dict:
    if url.startswith("sqlite"):
        return {}
    return {
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout_seconds,
        "pool_recycle": settings.db_pool_recycle_seconds,
    }


engine = create_engine(
    settings.database_url, pool_pre_ping=True, **_pool_options(settings.database_url)
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_ORG = "organization_id"
_PLATFORM = "platform"
_SET_CONTEXT = text(
    "SELECT set_config('app.current_org_id', :org, true), "
    "set_config('app.is_platform_admin', :platform, true), "
    # Per transaction, because a pooler in between refuses it as a startup option.
    "set_config('statement_timeout', :timeout, true)"
)


def _send_context(session: Session, connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        _SET_CONTEXT,
        {
            "org": session.info.get(_ORG) or "",
            "platform": "true" if session.info.get(_PLATFORM) else "false",
            "timeout": str(settings.db_statement_timeout_ms),
        },
    )


@event.listens_for(SessionLocal, "after_begin")
def _apply_context(session: Session, _transaction, connection: Connection) -> None:
    _send_context(session, connection)


def _bind(session: Session, org_id: str | None, platform: bool) -> None:
    session.info[_ORG] = org_id
    session.info[_PLATFORM] = platform
    if session.in_transaction():
        _send_context(session, session.connection())


def bind_organization(session: Session, org_id: UUID | str | None) -> None:
    """Limit the session to one organization, now and after every commit."""
    _bind(session, str(org_id) if org_id else None, platform=False)


def bind_platform(session: Session) -> None:
    """Let the session cross organizations. Keep the work done this way small."""
    _bind(session, None, platform=True)


def allow_slow_statements(session: Session) -> None:
    """Lift the statement timeout until the current transaction ends."""
    if session.connection().dialect.name == "postgresql":
        session.execute(text("SELECT set_config('statement_timeout', '0', true)"))


def release_connection(session: Session, *keep: object) -> None:
    """Commit and return the connection to the pool before slow work elsewhere.

    A model call takes seconds; a transaction left open across it keeps a
    connection from everyone else. Rows passed as ``keep`` stay readable but are no
    longer tracked. Reading any other row afterwards takes a connection again.
    """
    for row in keep:
        if row is not None:
            session.expunge(row)
    session.commit()


@contextmanager
def org_session(org_id: UUID | str) -> Iterator[Session]:
    """A session for work outside a request, limited to one organization."""
    with SessionLocal() as session:
        bind_organization(session, org_id)
        yield session


@contextmanager
def platform_session() -> Iterator[Session]:
    """A session for work outside a request that crosses organizations."""
    with SessionLocal() as session:
        bind_platform(session)
        yield session


def get_db() -> Generator[Session, None, None]:
    """The request's session, without a context until a dependency binds one."""
    with SessionLocal() as session:
        yield session


def get_db_for_admin() -> Generator[Session, None, None]:
    with platform_session() as session:
        yield session


def role_bypasses_rls(connection: Connection) -> bool:
    """True when PostgreSQL would ignore every policy for the connected role."""
    if connection.dialect.name != "postgresql":
        return False
    return bool(
        connection.execute(
            text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).scalar()
    )


def check_database_role(deployment_env: str) -> None:
    """Refuse to serve production traffic with tenant isolation switched off."""
    try:
        with engine.connect() as connection:
            bypasses = role_bypasses_rls(connection)
    except Exception as exc:  # noqa: BLE001
        # Readiness reports an unreachable database; do not crash-loop on it.
        logger.warning("Could not check the database role: %s", type(exc).__name__)
        return
    if not bypasses:
        return
    message = (
        "The database role is a superuser or has BYPASSRLS, so row-level "
        "security does not apply. Connect as the application role; see "
        "docs/operations/security-and-compliance.md."
    )
    if deployment_env == "production":
        raise RuntimeError(message)
    logger.warning(message)
