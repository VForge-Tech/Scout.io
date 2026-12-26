"""The public demo on PostgreSQL with pgvector, as the restricted role."""

import bcrypt
import pytest

from app.core.config import get_settings
from app.db.session import platform_session
from app.models import DailyAnalytics, KnowledgeSource, Organization, User
from scripts.seed_public_demo import demo_id, seed_public_demo, tidy


def test_seeding_and_asking(pgvector, client, monkeypatch):
    assert seed_public_demo() == {"indexed": 6, "failed": 0}
    assert seed_public_demo() == {"indexed": 0, "failed": 0}
    with platform_session() as db:
        titles = {s.config["title"] for s in db.query(KnowledgeSource)}
    assert "Returns, refunds and exchanges" in titles

    monkeypatch.setattr(get_settings(), "demo_enabled", True)
    monkeypatch.setattr(get_settings(), "mock_llm", True)
    token = client.post("/api/v1/auth/demo").json()["access_token"]
    answer = client.post(
        f"/api/v1/chatbots/{demo_id('customers')}/messages/stream",
        json={"content": "How long is the warranty for tents?"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 200 and '"type": "done"' in answer.text

    for _ in range(2):  # twice a day must not count twice
        assert tidy() == 0
    with platform_session() as db:
        total = db.query(DailyAnalytics).filter(DailyAnalytics.chatbot_id.isnot(None)).one()
        assert total.messages_count == 2


@pytest.mark.parametrize(
    "password, stays_active", [("DemoPass123!", False), ("changed-by-operator", True)]
)
def test_the_published_login_is_disabled(database, password, stays_active):
    with platform_session() as db:
        org = Organization(name="Acme Demo")
        db.add(org)
        db.flush()
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(4)).decode()
        db.add(User(email="demo@scout.io", hashed_password=hashed, organization_id=org.id))
        db.commit()
    downgrade = "import sys; sys.argv = ['alembic', 'downgrade', '0013']; sys.path.pop(0); "
    database.run("-c", downgrade + "from alembic.config import main; main()")
    database.run("scripts/migrate.py")
    with platform_session() as db:
        assert db.query(User).one().is_active is stays_active
