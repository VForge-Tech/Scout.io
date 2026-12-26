import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import bcrypt
import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Set the environment BEFORE importing app modules. SCOUT_DOTENV=off keeps a
# developer's backend/.env (real provider keys, a real database) out of tests.
# Each pytest-xdist worker gets its own database file so `-n auto` works.
_worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
_db_file = Path(tempfile.gettempdir()) / f"scout_test_{os.getpid()}_{_worker}.db"
TEST_DATABASE_URL = f"sqlite:///{_db_file.as_posix()}"

for _name in ("OPENAI", "ANTHROPIC", "TOGETHER", "GEMINI", "AZURE_OPENAI"):
    os.environ.pop(f"{_name}_API_KEY", None)
os.environ.update(
    {
        "SCOUT_DOTENV": "off",
        "DEPLOYMENT_ENV": "development",
        "DATABASE_URL": TEST_DATABASE_URL,
        "REDIS_URL": "redis://localhost:6379/0",
        "QDRANT_URL": "http://localhost:6333",
        "JWT_SECRET": "test-jwt-secret-min-32-chars-long",
        "CELERY_BROKER_URL": "redis://localhost:6379/1",
        "CELERY_RESULT_BACKEND": "redis://localhost:6379/1",
        "VAULT_ADDR": "http://localhost:8200",
        "RAZORPAY_KEY_ID": "rzp_test_placeholder",
        "RAZORPAY_KEY_SECRET": "test-secret-placeholder",
        "RAZORPAY_WEBHOOK_SECRET": "test-webhook-secret",
        "BILLING_ENABLED": "true",
    }
)

from app.api.deps import get_db, get_db_admin, get_db_with_org, get_db_for_admin, get_current_user
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import engine as app_engine
from app.main import app
from app.models import User

engine = create_engine(
    TEST_DATABASE_URL, connect_args={"check_same_thread": False}
)


@event.listens_for(engine, "connect")
def _no_fsync(dbapi_connection, _record):
    dbapi_connection.execute("PRAGMA synchronous=OFF")


TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db() -> Generator:
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_db_with_org() -> Generator:
    """Override for get_db_with_org - SQLite doesn't support RLS, so just yield db."""
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_db_admin() -> Generator:
    """Override for get_db_admin - SQLite doesn't support RLS, so just yield db."""
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def override_get_current_user() -> User:
    """Override for get_current_user - return a test user for authenticated endpoints."""
    # This is a minimal mock - tests that need a real user should create one in the test
    # and use the client fixture with manually set headers
    raise pytest.skip("Test requires manual auth setup")


def pytest_unconfigure(config):
    engine.dispose()
    app_engine.dispose()
    try:
        _db_file.unlink(missing_ok=True)
    except OSError:
        pass  # still open on Windows; it is in the temporary folder


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def cheap_bcrypt(monkeypatch):
    """Cost 4 instead of 12: hashing dominated the run time of the suite."""
    real = bcrypt.gensalt
    monkeypatch.setattr("bcrypt.gensalt", lambda rounds=12, prefix=b"2b": real(4, prefix))


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch) -> fakeredis.FakeRedis:
    """An empty in-memory Redis for each test, wherever the app asks for one."""
    server = fakeredis.FakeServer()
    client = fakeredis.FakeRedis(server=server)
    monkeypatch.setattr("app.core.redis_pool.RedisPool._client", client)
    monkeypatch.setattr(
        "redis.from_url",
        lambda url, **kw: fakeredis.FakeRedis(
            server=server, decode_responses=kw.get("decode_responses", False)
        ),
    )
    return client


@pytest.fixture
def db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client() -> Generator:
    # Override database dependencies to use test DB
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_with_org] = override_get_db_with_org
    app.dependency_overrides[get_db_admin] = override_get_db_admin
    app.dependency_overrides[get_db_for_admin] = override_get_db_admin
    
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def org_data():
    return {"name": "Test Organization", "configuration": {"plan": "free"}}


@pytest.fixture
def user_data():
    return {
        "email": "admin@test.com",
        "password": "testpass123",
        "full_name": "Admin User",
        "role": "admin",
    }
