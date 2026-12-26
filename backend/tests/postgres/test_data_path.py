"""What keeps the data path fast: indexes, short transactions, pages, counters."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import event, inspect, text

import app.core.billing.limits as limits
from app.core.ai.router import AIRouter
from app.db.base import Base
from app.db.session import org_session, platform_session
from app.models import AnalyticsEvent, Chatbot, ChatSession, Message, MessageCount, Organization

SAME_MOMENT = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def account(client):
    r = client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "testpass123"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org = client.get("/api/v1/organizations/me", headers=headers).json()["id"]
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()["id"]
    return org, bot, headers


@pytest.fixture
def statements(app_engine):
    seen = []

    def record(_conn, _cursor, statement, *_):
        if "set_config" not in statement:
            seen.append(statement)

    event.listen(app_engine, "before_cursor_execute", record)
    yield seen
    event.remove(app_engine, "before_cursor_execute", record)


def test_foreign_keys_are_indexed_and_models_match_the_database(app_engine):
    found = inspect(app_engine)
    missing = []
    for name, table in Base.metadata.tables.items():
        actual = {i["name"]: i["column_names"] for i in found.get_indexes(name)}
        leading = {columns[0] for columns in actual.values()}
        leading.add(found.get_pk_constraint(name)["constrained_columns"][0])
        missing += [
            f"{name}.{key['constrained_columns'][0]}"
            for key in found.get_foreign_keys(name)
            if key["constrained_columns"][0] not in leading
        ]
        for index in table.indexes:
            if actual.get(index.name) != [c.name for c in index.columns]:
                missing.append(index.name)
    assert missing == []


@pytest.mark.parametrize("path", ["widget/messages", "widget/messages/stream", "playground", "test"])
def test_no_connection_is_held_while_the_model_answers(
    client, account, pgvector, app_engine, monkeypatch, path
):
    _, bot, headers = account
    held = []

    def answer(self, messages, max_tokens):
        held.append(app_engine.pool.checkedout())
        return "An answer."

    monkeypatch.setattr(AIRouter, "_mock_generate", answer)
    if path == "playground":
        path = f"chatbots/{bot}/messages/stream"
    elif path == "test":
        path = f"developer/test-chatbot/{bot}"
    else:
        visitor = client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json()
        headers = {"Authorization": f"Bearer {visitor['token']}"}
    r = client.post(f"/api/v1/{path}", json={"content": "hello"}, headers=headers)
    assert r.status_code == 200, r.text
    assert held and set(held) == {0}
    assert app_engine.pool.checkedout() == 0


@pytest.mark.parametrize("newest_first", [False, True])
def test_pages_visit_every_row_once(client, account, newest_first):
    org, bot, headers = account
    with org_session(org) as db:
        if newest_first:
            path = "/api/v1/organizations/me/sessions"
            db.add_all(
                ChatSession(organization_id=org, chatbot_id=bot, started_at=SAME_MOMENT)
                for _ in range(7)
            )
        else:
            path = "/api/v1/chatbots"
            db.add_all(
                Chatbot(organization_id=org, name=str(n), created_at=SAME_MOMENT) for n in range(6)
            )
        db.commit()
    seen, cursor = [], None
    for _ in range(3):
        r = client.get(path, params={"limit": 3, "cursor": cursor}, headers=headers)
        assert r.status_code == 200, r.text
        seen += [row["id"] for row in r.json()]
        cursor = r.headers.get("X-Next-Cursor")
    assert cursor is None
    assert len(seen) == len(set(seen)) == 7
    for bad in ({"limit": 201}, {"limit": 0}, {"cursor": "nonsense"}):
        assert client.get(path, params=bad, headers=headers).status_code == 422


def test_session_list_counts_messages_in_one_query(client, account, statements):
    org, bot, headers = account
    with org_session(org) as db:
        sessions = [ChatSession(organization_id=org, chatbot_id=bot) for _ in range(20)]
        db.add_all(sessions)
        db.flush()
        db.add_all(
            Message(session_id=s.id, role="user", content="hi") for s in sessions[:5] for _ in "ab"
        )
        db.commit()
    statements.clear()
    rows = client.get("/api/v1/organizations/me/sessions", headers=headers).json()
    assert sorted(r["message_count"] for r in rows) == [0] * 15 + [2] * 5
    assert len(statements) == 3, statements  # user, sessions, counts


def test_quota_holds_under_concurrent_messages(account, monkeypatch):
    org_id, bot, _ = account
    plan = limits.get_plan("free")
    monkeypatch.setattr(limits, "billing_enabled", lambda: True)
    monkeypatch.setattr(
        limits,
        "resolve_plan",
        lambda org: type("Plan", (), {"name": plan.name, "monthly_message_limit": 5}),
    )
    with org_session(org_id) as db:
        session = ChatSession(organization_id=org_id, chatbot_id=bot)
        db.add(session)
        db.flush()
        # Stored before the counter existed: the first count must include them.
        db.add_all(Message(session_id=session.id, role="user", content="old") for _ in range(2))
        db.commit()
        session_id = session.id
    together = threading.Barrier(8)

    def send(_):
        with org_session(org_id) as db:
            org = db.query(Organization).one()
            together.wait(timeout=20)
            try:
                limits.take_message(db, org)
            except HTTPException as exc:
                return exc.status_code
            db.add(Message(session_id=session_id, role="user", content="new"))
            db.commit()
            return 200

    with ThreadPoolExecutor(8) as pool:
        results = sorted(pool.map(send, range(8)))
    assert results == [200] * 3 + [402] * 5
    with org_session(org_id) as db:
        assert db.query(MessageCount).one().messages == db.query(Message).count() == 5


def test_statements_have_a_time_limit(account, monkeypatch):
    monkeypatch.setattr("app.db.session.settings.db_statement_timeout_ms", 100)
    with org_session(account[0]) as db:
        with pytest.raises(Exception, match="statement timeout"):
            db.execute(text("SELECT pg_sleep(5)"))


def test_onboarding_funnel(client, account):
    from app.api.deps import require_platform_admin
    from app.main import app

    org, _, _ = account
    with platform_session() as db:
        db.add_all(Organization(name=f"empty {n}") for n in range(3))
        db.add_all(
            AnalyticsEvent(organization_id=org, event_type=kind, payload=payload)
            for kind, payload in (
                ("feedback", {"rating": "up"}),
                ("feedback", {"rating": "up"}),
                ("feedback", {"rating": "down"}),
                ("onboarding.step", {"step": "create_chatbot"}),
            )
        )
        db.commit()
    app.dependency_overrides[require_platform_admin] = lambda: None
    r = client.get("/api/v1/admin/onboarding/funnel", params={"limit": 2})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["summary"] == {
        "total_organizations": 4,
        "with_chatbot": 1,
        "with_knowledge_source": 0,
        "with_widget_session": 0,
        "with_teammate": 0,
        "feedback_up": 2,
        "feedback_down": 1,
    }
    assert len(data["funnel"]) == 2 and len(data["feedback"]) == 3
    rest = client.get(
        "/api/v1/admin/onboarding/funnel", params={"cursor": r.headers["X-Next-Cursor"]}
    ).json()["funnel"]
    assert [row["steps_completed"] for row in rest if row["has_chatbot"]] == [["create_chatbot"]]
