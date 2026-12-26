"""Requests end to end as the application role, with pgvector as the store."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.knowledge.engine import KnowledgeEngine
from app.db.session import org_session, platform_session
from app.domain.offboarding.service import OffboardingService
from app.models import BackgroundJob, LLMUsage, Message, Organization, User
from app.tasks import embedding_tasks
from tests.worker import work


def _register(client, name):
    body = {"email": f"{name}@example.com", "password": "testpass123", "organization_name": name}
    r = client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_two_tenants_from_registration_to_answer(client, pgvector):
    a, b = _register(client, "alpha"), _register(client, "beta")
    login = client.post(
        "/api/v1/auth/login", json={"email": "alpha@example.com", "password": "testpass123"}
    )
    assert login.status_code == 200, login.text
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login.json()["refresh_token"]}
    )
    assert refreshed.status_code == 200, refreshed.text

    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=a).json()["id"]
    assert client.get("/api/v1/chatbots", headers=b).json() == []
    assert client.get(f"/api/v1/chatbots/{bot}", headers=b).status_code == 404
    assert client.put(f"/api/v1/chatbots/{bot}", json={"name": "New"}, headers=a).json()[
        "name"
    ] == "New"
    r = client.put("/api/v1/organizations/me", json={"name": "Renamed"}, headers=a)
    assert (r.status_code, r.json()["name"]) == (200, "Renamed")

    base = f"/api/v1/chatbots/{bot}/knowledge-sources"
    source = client.post(
        base, json={"source_type": "text", "uri": "Refunds take five days."}, headers=a
    ).json()["id"]
    done = embedding_tasks.process_knowledge_source.apply(args=[source]).get()
    assert done == {"status": "completed", "chunks": 1}

    visitor = client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json()
    token = {"Authorization": f"Bearer {visitor['token']}"}
    for path in ("messages", "messages/stream"):
        r = client.post(f"/api/v1/widget/{path}", json={"content": "refunds?"}, headers=token)
        assert r.status_code == 200, r.text
    [session] = client.get("/api/v1/organizations/me/sessions", headers=a).json()
    stored = f"/api/v1/organizations/me/sessions/{session['id']}/messages"
    assert [m["role"] for m in client.get(stored, headers=a).json()] == ["user", "assistant"] * 2
    assert client.get(stored, headers=b).status_code == 404
    with platform_session() as db:
        roles = [m.role for m in db.query(Message).order_by(Message.created_at)]
        assert roles == ["user", "assistant"] * 2
        assert db.query(LLMUsage).count() >= 1

    assert client.delete(f"{base}/{source}", headers=a).status_code == 204
    assert client.post(f"{base}/{source}/restore", headers=b).status_code == 404
    assert client.post(f"{base}/{source}/restore", headers=a).status_code == 200
    assert client.delete(f"{base}/{source}", headers=a).status_code == 204
    # Removing the chatbot removes what had been deleted before it as well.
    assert client.delete(f"/api/v1/chatbots/{bot}", headers=a).status_code == 204
    with platform_session() as db:
        db.query(BackgroundJob).update({"due_at": datetime.now(timezone.utc)})
        db.commit()
    assert "trash.remove done" in work()
    with platform_session() as db:
        assert db.execute(text("SELECT count(*) FROM knowledge_vectors")).scalar() == 0


@pytest.fixture
def orgs():
    with platform_session() as db:
        rows = [Organization(name=n) for n in ("a", "b")]
        db.add_all(rows)
        db.commit()
        return [str(o.id) for o in rows]


def test_vectors_are_replaced_and_stay_with_their_tenant(orgs, pgvector):
    engine = KnowledgeEngine()
    a, b = orgs
    engine.replace_source("s1", a, ["old price list", "opening hours"])
    engine.replace_source("s1", a, ["opening hours", "new price list"])
    engine.replace_source("s2", b, ["price of b"])
    found = engine.retrieve("price list", a)
    assert found[0]["text"] == "new price list"
    assert sorted(r["text"] for r in found) == ["new price list", "opening hours"]
    with org_session(b) as db:
        assert db.execute(text("SELECT text FROM knowledge_vectors")).scalars().all() == [
            "price of b"
        ]


def test_words_are_matched_while_embeddings_are_down(orgs, pgvector, monkeypatch):
    engine, (a, b) = KnowledgeEngine(), orgs
    engine.replace_source(uuid4(), a, ["Refunds take five days.", "We sell tents."])
    engine.replace_source(uuid4(), b, ["Refunds of b take a year."])

    def down(*_args, **_kwargs):
        raise ConnectionError("provider")

    monkeypatch.setattr(engine.embedding_service, "embed_query", down)
    hits = engine.retrieve("How long does a refund take? '; & | !", a)
    assert [hit["text"] for hit in hits] == ["Refunds take five days."] and engine.degraded
    assert engine.retrieve("?!", a) == []


def test_offboarding_removes_one_tenant_only(client, pgvector, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    engine = KnowledgeEngine()
    for name in ("alpha", "beta"):
        _register(client, name)
    with platform_session() as db:
        gone, kept = db.query(Organization).order_by(Organization.name).all()
        admin = db.query(User).filter(User.organization_id == kept.id).one()
        for org in (gone, kept):
            engine.replace_source(f"source-{org.name}", str(org.id), ["text"])
        gone_id, kept_id = gone.id, kept.id
        OffboardingService(db).execute(gone, admin.id)
        db.commit()
    with platform_session() as db:
        assert [o.id for o in db.query(Organization)] == [kept_id]
        assert [u.organization_id for u in db.query(User)] == [kept_id]
        left = db.execute(text("SELECT organization_id FROM knowledge_vectors")).scalars().all()
        assert left == [str(kept_id)] and str(gone_id) not in left


def test_api_key_works_under_row_level_security(client):
    a = _register(client, "alpha")
    _register(client, "beta")
    r = client.post("/api/v1/developer/api-keys", json={"name": "ci"}, headers=a)
    headers = {"X-API-Key": r.json()["full_key"]}
    r = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers)
    assert r.status_code == 201, r.text
    assert len(client.get("/api/v1/chatbots", headers=headers).json()) == 1


def test_deleting_a_customer_stays_inside_the_organization(client, pgvector):
    a, b = _register(client, "alpha"), _register(client, "beta")
    for headers in (a, b):
        bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()["id"]
        visitor = client.post(
            "/api/v1/widget/sessions", json={"chatbot_id": bot, "customer_id": "ann"}
        ).json()
        token = {"Authorization": f"Bearer {visitor['token']}"}
        r = client.post("/api/v1/widget/messages", json={"content": "Hello"}, headers=token)
        assert r.status_code == 200, r.text
    path, ann = "/api/v1/organizations/me/customers", {"customer_id": "ann"}
    exported = client.post(f"{path}/export", json=ann, headers=a).json()["conversations"]
    assert [m["role"] for c in exported for m in c["messages"]] == ["user", "assistant"]
    deleted = client.post(f"{path}/delete", json=ann, headers=a)
    assert deleted.json() == {"conversations": 1, "messages": 2}, deleted.text
    with platform_session() as db:
        assert db.query(Message).count() == 2
