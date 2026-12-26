"""The application on real PostgreSQL, connected the way production should be.

``scripts/migrate.py`` runs as a plain owner role and creates the application
role, so nothing here connects as a superuser except the setup itself. Skipped
unless TEST_POSTGRES_URL names a server where databases and roles can be created.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

import app.core.knowledge.pgvector_store as pgvector_store
import app.db.session as session_module
from app.core.config import get_settings
from app.db.base import Base

SERVER_URL = os.environ.get("TEST_POSTGRES_URL")
BACKEND = Path(__file__).resolve().parents[2]
DIMENSION = 64


def pytest_collection_modifyitems(items):
    if SERVER_URL:
        return
    here = Path(__file__).parent
    for item in items:
        if here in item.path.parents:
            item.add_marker(pytest.mark.skip(reason="TEST_POSTGRES_URL is not set"))


class Database:
    def __init__(self, name: str):
        base = make_url(SERVER_URL)
        self.name, self.owner, self.app_role = name, f"{name}_owner", f"{name}_app"
        self.admin_url = base.set(database=name)
        self.owner_url = base.set(database=name, username=self.owner, password="owner-pw")
        self.app_url = base.set(database=name, username=self.app_role, password="app-pw")

    def run(self, *command: str) -> None:
        env = {
            **os.environ,
            "DATABASE_URL": self.app_url.render_as_string(hide_password=False),
            "MIGRATION_DATABASE_URL": self.owner_url.render_as_string(hide_password=False),
            "PGVECTOR_ENABLED": "true",
            "EMBEDDING_DIMENSION": str(DIMENSION),
        }
        done = subprocess.run(
            [sys.executable, *command], cwd=BACKEND, env=env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr[-3000:]


@pytest.fixture(scope="session")
def database():
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    database = Database(f"scout_test_{os.getpid()}_{worker}")
    server = create_engine(SERVER_URL, isolation_level="AUTOCOMMIT")
    with server.connect() as c:
        c.execute(text(f"CREATE ROLE {database.owner} LOGIN CREATEROLE PASSWORD 'owner-pw'"))
        c.execute(text(f"CREATE DATABASE {database.name} OWNER {database.owner}"))
    admin = create_engine(database.admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("CREATE EXTENSION vector"))
    try:
        database.run("scripts/migrate.py")
        yield database
    finally:
        admin.dispose()
        with server.connect() as c:
            c.execute(text(f"DROP DATABASE {database.name} WITH (FORCE)"))
            c.execute(text(f"DROP ROLE IF EXISTS {database.app_role}"))
            c.execute(text(f"DROP ROLE {database.owner}"))
        server.dispose()


@pytest.fixture(scope="session")
def app_engine(database):
    engine = create_engine(database.app_url)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def setup_db(database, app_engine, monkeypatch):
    """Point the application at PostgreSQL and start from empty tables."""
    previous = session_module.SessionLocal.kw["bind"]
    session_module.SessionLocal.configure(bind=app_engine)
    monkeypatch.setattr(session_module, "engine", app_engine)
    monkeypatch.setattr(pgvector_store, "engine", app_engine)
    yield
    session_module.SessionLocal.configure(bind=previous)
    admin = create_engine(database.admin_url)
    with admin.begin() as c:
        tables = ", ".join([*Base.metadata.tables, "knowledge_vectors"])
        c.execute(text(f"TRUNCATE {tables} CASCADE"))
    admin.dispose()


@pytest.fixture
def pgvector(monkeypatch):
    """Settings for pgvector as the only store, with offline embeddings."""
    changed = get_settings().model_copy(
        update={
            "mock_llm": True,
            "pgvector_enabled": True,
            "qdrant_enabled": False,
            "embedding_dimension": DIMENSION,
        }
    )
    for module in (
        "app.core.knowledge.embeddings",
        "app.core.knowledge.engine",
        "app.core.knowledge.pgvector_store",
        "app.core.knowledge.qdrant_store",
        "app.core.ai.router",
    ):
        monkeypatch.setattr(f"{module}.settings", changed)
    monkeypatch.setattr("app.domain.offboarding.service.get_settings", lambda: changed)
    return changed
