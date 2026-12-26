"""The public demo: what a visitor can reach, and what stops them."""

import re

import pytest

from app.core.config import get_settings
from app.core.demo import ALLOWED, ANSWER, DEMO_ORG_ID, DEMO_USER_ID
from app.core.security import decode_token
from app.models import Chatbot, ChatSession, KnowledgeSource, Organization, User
from scripts.seed_public_demo import _forget_old_conversations, _write_rows, demo_id
from tests.test_route_auth import _operations

BOT = demo_id("customers")


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "demo_enabled", True)
    monkeypatch.setattr(s, "mock_llm", True)
    monkeypatch.setattr(s, "mock_llm_latency_ms", 0)
    # The API would otherwise index the documents when it starts.
    monkeypatch.setattr("scripts.seed_public_demo.seed_in_background", lambda: None)
    return s


@pytest.fixture
def visitor(settings, client, db):
    _write_rows(db)
    db.commit()
    token = client.post("/api/v1/auth/demo").json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _ask(client, headers, text="What does delivery cost?"):
    url = f"/api/v1/chatbots/{BOT}/messages/stream"
    return client.post(url, json={"content": text}, headers=headers)


def test_no_demo_unless_it_is_enabled(client):
    assert client.post("/api/v1/auth/demo").status_code == 404


def test_sign_in_waits_for_the_demo_data(settings, client):
    assert client.post("/api/v1/auth/demo").status_code == 503


def test_a_session_lasts_30_minutes_and_cannot_be_renewed(visitor, client):
    body = client.post("/api/v1/auth/demo").json()
    claims = decode_token(body["access_token"])
    assert claims["exp"] - claims["iat"] == body["expires_in"] == 1800
    assert claims["org_id"] == str(DEMO_ORG_ID)
    assert "refresh_token" not in body
    renewed = client.post("/api/v1/auth/refresh", json={"refresh_token": body["access_token"]})
    assert renewed.status_code == 401


def test_only_listed_operations_work(visitor, client):
    """Every route of the API is tried with a visitor's session."""
    not_theirs = {
        path
        for _, path in _operations()
        if path.startswith(("/health", "/metrics", "/api/v1/auth/", "/api/v1/widget/"))
        or path == "/api/v1/webhooks/razorpay"
    } - {path for _, path in ALLOWED}
    not_theirs -= {p for p in not_theirs if p.startswith("/api/v1/auth/mfa/") and "login" not in p}
    outcome = {}
    for method, path in sorted(_operations()):
        if path in not_theirs or (method, path) == ANSWER:
            continue
        url = re.sub(r"\{[^}]+\}", str(BOT), path)
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        response = client.request(method, url, json=body, headers=visitor)
        outcome[method, path] = response.status_code
    allowed = {operation for operation, status in outcome.items() if status != 403}
    assert allowed == ALLOWED - {ANSWER}
    assert not [op for op, status in outcome.items() if status >= 500]


def test_writes_change_nothing(visitor, client, db):
    def rows():
        db.expire_all()
        return [db.query(m).count() for m in (Chatbot, KnowledgeSource, Organization, User)]

    before = rows()
    base = f"/api/v1/chatbots/{BOT}"
    for method, path, body in (
        ("DELETE", base, None),
        ("PUT", base, {"name": "defaced"}),
        ("POST", "/api/v1/chatbots", {"name": "mine"}),
        ("DELETE", f"{base}/knowledge-sources/{demo_id('customers/returns.md')}", None),
        ("POST", f"{base}/knowledge-sources", {"source_type": "text", "uri": "x"}),
        ("PUT", "/api/v1/organizations/me", {"name": "defaced"}),
        ("POST", "/api/v1/developer/api-keys", {"name": "k"}),
        ("POST", "/api/v1/auth/mfa/setup", {"password": "x"}),
    ):
        response = client.request(method, path, json=body, headers=visitor)
        assert response.status_code == 403, (method, path)
        assert "read-only" in response.json()["detail"]
    assert rows() == before
    assert db.get(Chatbot, BOT).name == "Fernhill customer support"


def test_the_rules_do_not_touch_other_organizations(settings, client):
    r = client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "testpass123"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.post("/api/v1/chatbots", json={"name": "b"}, headers=headers).status_code == 201


def test_a_visitor_can_ask_until_the_limit(visitor, client, settings, monkeypatch):
    monkeypatch.setattr(settings, "demo_messages_per_visitor", "2/hour")
    first = _ask(client, visitor)
    assert first.status_code == 200 and '"type": "done"' in first.text
    assert [_ask(client, visitor).status_code for _ in range(2)] == [200, 429]
    # A new session starts a new count for the visitor, not for the address.
    monkeypatch.setattr(settings, "demo_messages_per_address", "2/hour")
    token = client.post("/api/v1/auth/demo").json()["access_token"]
    assert _ask(client, {"Authorization": f"Bearer {token}"}).status_code == 429


def test_the_widget_shares_the_address_limit(visitor, client, settings, monkeypatch):
    monkeypatch.setattr(settings, "demo_messages_per_address", "1/hour")
    session = client.post("/api/v1/widget/sessions", json={"chatbot_id": str(BOT)}).json()
    headers = {"Authorization": f"Bearer {session['token']}"}
    codes = [
        client.post("/api/v1/widget/messages", json={"content": "hi"}, headers=headers).status_code
        for _ in range(2)
    ]
    assert codes == [200, 429]


def test_sign_in_is_limited_per_address(visitor, client, settings, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_demo_sign_in", "1/hour")
    assert client.post("/api/v1/auth/demo").status_code == 429


def test_the_demo_account_cannot_sign_in_with_a_password(visitor, client):
    body = {"email": "visitor@demo.example", "password": "demo"}
    assert client.post("/api/v1/auth/login", json=body).status_code == 401


def test_registration_can_be_closed(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "registration_enabled", False)
    body = {"email": "a@example.com", "password": "testpass123"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 403


def test_seeding_again_changes_only_what_changed(db):
    first = _write_rows(db)
    assert len(first) == 6
    db.flush()  # the test session does not flush by itself
    for source in db.query(KnowledgeSource):
        source.sync_status = "completed"
    db.commit()
    assert _write_rows(db) == []
    db.get(KnowledgeSource, first[0]).uri = "an older text"
    db.commit()
    assert _write_rows(db) == [first[0]]


def test_old_conversations_are_forgotten(db):
    from datetime import datetime, timedelta, timezone

    _write_rows(db)
    now = datetime.now(timezone.utc)
    for age in (1, 8):
        db.add(
            ChatSession(
                organization_id=DEMO_ORG_ID, chatbot_id=BOT, started_at=now - timedelta(days=age)
            )
        )
    db.commit()
    assert _forget_old_conversations(db) == 1
    assert db.query(ChatSession).count() == 1


def test_snippet_names_this_api_and_a_real_script(visitor, client, settings, monkeypatch):
    url = f"/api/v1/developer/widget-snippet?chatbot_id={BOT}"
    snippet = client.get(url, headers=visitor).json()["snippet"]
    assert "apiUrl: 'http://testserver'" in snippet and settings.widget_script_url in snippet
    monkeypatch.setattr(settings, "public_api_url", "https://api.example.com/")
    snippet = client.get(url, headers=visitor).json()["snippet"]
    assert "apiUrl: 'https://api.example.com'" in snippet
    assert client.get(f"{url}&theme=');alert(1)//", headers=visitor).status_code == 422


@pytest.mark.parametrize(
    "path, allowed", [("/api/v1/widget/sessions", "*"), ("/api/v1/auth/login", None)]
)
def test_only_the_widget_answers_every_origin(client, path, allowed):
    headers = {"Origin": "https://shop.example", "Access-Control-Request-Method": "POST"}
    response = client.options(path, headers=headers)
    assert response.headers.get("access-control-allow-origin") == allowed
    assert not (allowed and "access-control-allow-credentials" in response.headers)


def test_demo_user_is_a_plain_member(visitor, db):
    assert db.get(User, DEMO_USER_ID).role == "member"
