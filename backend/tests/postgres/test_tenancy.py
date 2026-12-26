"""Row-level security as the application role: the database refuses, not the query."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.db.session import (
    SessionLocal,
    bind_organization,
    check_database_role,
    org_session,
    platform_session,
    role_bypasses_rls,
)
from app.models import Chatbot, ChatSession, Message, Organization, User


@pytest.fixture
def tenants():
    ids = {}
    with platform_session() as db:
        for name in ("a", "b"):
            org = Organization(name=name)
            db.add(org)
            db.flush()
            bot = Chatbot(organization_id=org.id, name=f"bot {name}", behaviour="balanced")
            db.add_all(
                [bot, User(email=f"{name}@x.test", hashed_password="x", organization_id=org.id)]
            )
            db.flush()
            session = ChatSession(organization_id=org.id, chatbot_id=bot.id)
            db.add(session)
            db.flush()
            db.add(Message(session_id=session.id, role="user", content=name))
            ids[name] = {"org": org.id, "bot": bot.id, "session": session.id}
        db.commit()
    return ids


def test_the_application_role_is_subject_to_policies(app_engine):
    with app_engine.connect() as c:
        assert role_bypasses_rls(c) is False
    check_database_role("production")


def test_every_table_with_an_organization_is_forced(app_engine):
    with app_engine.connect() as c:
        rows = c.execute(
            text(
                """
                SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity,
                       (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid)
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind = 'r'
                """
            )
        ).fetchall()
    exposed = {name for name, forced, policies in rows if not forced or policies < 2}
    assert exposed == {"alembic_version", "system_config"}


@pytest.mark.parametrize("model", [Organization, User, Chatbot, ChatSession, Message])
def test_no_context_means_no_rows(tenants, model):
    with SessionLocal() as db:
        assert db.query(model).count() == 0
    with org_session(tenants["a"]["org"]) as db:
        assert db.query(model).count() == 1
    with platform_session() as db:
        assert db.query(model).count() == 2


def test_the_context_survives_a_commit_and_does_not_leak_to_the_next_session(tenants):
    with org_session(tenants["a"]["org"]) as db:
        assert db.query(Chatbot).count() == 1
        db.commit()
        assert db.query(Chatbot).count() == 1
        db.rollback()
        assert db.query(Chatbot).count() == 1
    with SessionLocal() as db:
        assert db.query(Chatbot).count() == 0


def test_rebinding_takes_effect_inside_a_transaction(tenants):
    with org_session(tenants["a"]["org"]) as db:
        assert db.query(Chatbot).one().name == "bot a"
        bind_organization(db, tenants["b"]["org"])
        assert db.query(Chatbot).one().name == "bot b"


def test_another_tenants_rows_cannot_be_changed(tenants):
    with org_session(tenants["a"]["org"]) as db:
        other = db.query(Chatbot).filter(Chatbot.id == tenants["b"]["bot"])
        assert other.update({"name": "taken"}) == 0
        assert other.delete() == 0
        db.commit()
    with platform_session() as db:
        assert db.get(Chatbot, tenants["b"]["bot"]).name == "bot b"


def test_rows_cannot_be_written_into_another_tenant(tenants):
    with org_session(tenants["a"]["org"]) as db:
        db.add(Chatbot(organization_id=tenants["b"]["org"], name="x", behaviour="fast"))
        with pytest.raises(ProgrammingError, match="row-level security"):
            db.commit()
    with org_session(tenants["a"]["org"]) as db:
        db.add(Message(session_id=tenants["b"]["session"], role="user", content="x"))
        with pytest.raises(ProgrammingError, match="row-level security"):
            db.commit()
    with org_session(tenants["a"]["org"]) as db, pytest.raises(ProgrammingError):
        db.query(Chatbot).update({"organization_id": tenants["b"]["org"]})


def test_the_application_role_cannot_change_the_schema(app_engine):
    for statement in (
        "ALTER TABLE users DISABLE ROW LEVEL SECURITY",
        "DROP POLICY org_isolation_policy ON users",
        "DELETE FROM alembic_version",
    ):
        with app_engine.connect() as c, pytest.raises(ProgrammingError):
            c.execute(text(statement))


def test_unknown_organization_sees_nothing(tenants):
    with org_session(uuid4()) as db:
        assert db.query(User).count() == 0


def test_migrations_go_down_one_step_and_up_again(database, tenants):
    database.run("-P", "-m", "alembic.config", "downgrade", "0010")
    database.run("scripts/migrate.py")
    with org_session(tenants["a"]["org"]) as db:
        assert db.query(Chatbot).count() == 1
