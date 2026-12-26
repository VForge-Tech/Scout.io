"""Prepare the database for a release. Safe to run again, and from two places at once.

Runs migrations, creates the vector table when pgvector is the store, and gives
the application role access. Uses MIGRATION_DATABASE_URL (the owner) when set and
DATABASE_URL otherwise.
"""

import logging
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.append(str(BACKEND))  # last: backend/alembic would hide the library

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.knowledge.pgvector_store import create_vector_table  # noqa: E402
from app.db.roles import ensure_app_role  # noqa: E402


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")

    engine = create_engine(settings.migration_database_url or settings.database_url)
    if engine.dialect.name != "postgresql":
        return 0
    with engine.begin() as connection:
        if settings.pgvector_enabled:
            create_vector_table(connection, settings.embedding_dimension)
        ensure_app_role(connection, settings.database_url)
    engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
