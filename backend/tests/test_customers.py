"""Export and deletion of what one customer wrote."""

from app.models import AuditLog, ChatSession, Message

API = "/api/v1"


def _organization(client, email):
    tokens = client.post(
        f"{API}/auth/register", json={"email": email, "password": "password-1"}
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    bot = client.post(f"{API}/chatbots", json={"name": "Shop"}, headers=headers).json()["id"]
    return headers, bot


def _conversation(client, db, bot, customer, text):
    session = client.post(
        f"{API}/widget/sessions", json={"chatbot_id": bot, "customer_id": customer}
    ).json()["session_id"]
    from uuid import UUID

    db.add(Message(session_id=UUID(session), role="user", content=text))
    db.commit()


def _post(client, headers, what, customer="ann@example.com"):
    return client.post(
        f"{API}/organizations/me/customers/{what}", json={"customer_id": customer}, headers=headers
    )


def test_export_holds_the_customers_conversations_and_nobody_elses(client, db):
    ours, bot = _organization(client, "a@example.com")
    theirs, other_bot = _organization(client, "b@example.com")
    _conversation(client, db, bot, "ann@example.com", "Where is my parcel?")
    _conversation(client, db, bot, "bob@example.com", "Hello from Bob")
    _conversation(client, db, other_bot, "ann@example.com", "Asked at another company")

    body = _post(client, ours, "export")
    assert body.status_code == 200, body.text
    conversations = body.json()["conversations"]
    assert [m["content"] for c in conversations for m in c["messages"]] == ["Where is my parcel?"]
    assert _post(client, ours, "export", "nobody").json()["conversations"] == []


def test_delete_removes_only_that_customer(client, db, fake_redis):
    ours, bot = _organization(client, "a@example.com")
    _, other_bot = _organization(client, "b@example.com")
    _conversation(client, db, bot, "ann@example.com", "Where is my parcel?")
    _conversation(client, db, bot, "bob@example.com", "Hello from Bob")
    _conversation(client, db, other_bot, "ann@example.com", "Asked at another company")
    session = db.query(ChatSession).filter(ChatSession.customer_id == "ann@example.com").first()
    organization = db.query(ChatSession).filter(ChatSession.customer_id == "bob@example.com").one()
    fake_redis.set(f"opt_cache:{organization.organization_id}:x", "Your parcel, Ann")

    assert _post(client, ours, "delete").json() == {"conversations": 1, "messages": 1}

    db.expire_all()
    assert {m.content for m in db.query(Message)} == {"Hello from Bob", "Asked at another company"}
    assert not fake_redis.exists(f"opt_cache:{organization.organization_id}:x")
    logged = db.query(AuditLog).filter(AuditLog.action == "customer_deleted").one()
    assert "ann" not in str(logged.details) and session is not None
    assert _post(client, ours, "delete").json() == {"conversations": 0, "messages": 0}


def test_an_api_key_is_not_enough(client):
    headers, _ = _organization(client, "a@example.com")
    key = client.post(
        f"{API}/developer/api-keys", json={"name": "server"}, headers=headers
    ).json()["full_key"]
    for what in ("export", "delete"):
        assert _post(client, {"X-API-Key": key}, what).status_code == 403
