from app.core.security import verify_password
from app.models import Chatbot, KnowledgeSource, Organization, User
from scripts.seed_demo import DEMO_EMAIL, seed_demo

PUBLISHED = "DemoPass123!"


def _stored(db) -> str:
    db.expire_all()
    return db.query(User).filter(User.email == DEMO_EMAIL).one().hashed_password


def test_seed_generates_a_password(db):
    result = seed_demo(db, index=False)
    assert len(result["password"]) >= 16
    assert verify_password(result["password"], _stored(db))
    assert not verify_password(PUBLISHED, _stored(db))


def test_seeding_twice_changes_nothing(db):
    seed_demo(db, index=False)
    before = _stored(db)
    again = seed_demo(db, index=False)
    assert again["password"] is None
    assert _stored(db) == before
    assert [db.query(m).count() for m in (Organization, User, Chatbot, KnowledgeSource)] == [1, 1, 1, 1]


def test_reset_replaces_the_password(db):
    first = seed_demo(db, index=False)["password"]
    second = seed_demo(db, reset_password=True, index=False)["password"]
    assert verify_password(second, _stored(db))
    assert not verify_password(first, _stored(db))


def test_password_can_be_supplied(db, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "chosen-by-operator")
    assert seed_demo(db, index=False)["password"] == "chosen-by-operator"
