import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import bcrypt
import fakeredis
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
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

from app.db.base import Base
from app.db.session import engine as app_engine
from app.main import app

engine = create_engine(
    TEST_DATABASE_URL, connect_args={"check_same_thread": False}
)


@event.listens_for(engine, "connect")
@event.listens_for(app_engine, "connect")
def _no_fsync(dbapi_connection, _record):
    dbapi_connection.execute("PRAGMA synchronous=OFF")


TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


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


CHEAP_HASH = bcrypt.hashpw(b"nobody", bcrypt.gensalt(4)).decode()


@pytest.fixture(autouse=True)
def cheap_bcrypt(monkeypatch):
    """Cost 4 instead of 12: hashing dominated the run time of the suite."""
    real = bcrypt.gensalt
    monkeypatch.setattr("bcrypt.gensalt", lambda rounds=12, prefix=b"2b": real(4, prefix))
    monkeypatch.setattr("app.core.security.auth._NOBODY_BCRYPT", CHEAP_HASH)


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch) -> fakeredis.FakeRedis:
    """An empty in-memory Redis for each test, wherever the app asks for one."""
    server = fakeredis.FakeServer()
    client = fakeredis.FakeRedis(server=server)
    monkeypatch.setattr("app.core.redis_pool.RedisPool._client", client)
    monkeypatch.setattr("app.core.redis_pool._paused_until", 0.0)
    monkeypatch.setattr(
        "redis.from_url",
        lambda url, **kw: fakeredis.FakeRedis(
            server=server, decode_responses=kw.get("decode_responses", False)
        ),
    )
    return client


@pytest.fixture(autouse=True)
def memory_qdrant(monkeypatch) -> QdrantClient:
    """An empty in-memory Qdrant for each test, so none waits for a refused connection."""
    client = QdrantClient(":memory:")
    monkeypatch.setattr("app.core.knowledge.qdrant_store.QdrantClient", lambda **_: client)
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
    """The app with its real session handling; DATABASE_URL is the test database."""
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
