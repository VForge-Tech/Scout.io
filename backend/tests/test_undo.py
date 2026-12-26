"""Deleting hides at once, can be undone for a while, and then removes for good."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.knowledge.engine import KnowledgeEngine
from app.models import BackgroundJob, Chatbot, KnowledgeSource, Organization, Policy, User
from tests.worker import work

API = "/api/v1"


@pytest.fixture(autouse=True)
def local_embeddings(monkeypatch):
    monkeypatch.setattr(
        "app.core.knowledge.embeddings.EmbeddingService.embed_texts",
        lambda self, texts, *_, **__: [[1.0] * self.dimensions for _ in texts],
    )


@pytest.fixture
def signed_in(client):
    tokens = client.post(
        f"{API}/auth/register", json={"email": "a@example.com", "password": "password-1"}
    ).json()
    client.headers["Authorization"] = f"Bearer {tokens['access_token']}"
    return client


@pytest.fixture
def bot(signed_in):
    return signed_in.post(f"{API}/chatbots", json={"name": "Shop"}).json()["id"]


def _source(client, bot, text="Refunds take five days."):
    source = client.post(
        f"{API}/chatbots/{bot}/knowledge-sources", json={"source_type": "text", "uri": text}
    ).json()["id"]
    client.post(f"{API}/chatbots/{bot}/knowledge-sources/{source}/sync")
    work()
    return source


def _policy(client, path, name="No prices"):
    body = {"name": name, "policy_type": "content_filter", "rules": {"blocked_terms": ["x"]}}
    return client.post(f"{API}{path}", json=body).json()["id"]


def _later(db):
    """Let the undo window pass."""
    past = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.query(BackgroundJob).filter(BackgroundJob.finished_at.is_(None)).update({"due_at": past})
    db.commit()


def _found(client, bot):
    r = client.get(f"{API}/debug/retrieve", params={"query": "refunds", "chatbot_id": bot})
    assert r.status_code == 200, r.text
    return "Refunds take five days." in r.text


def test_a_deleted_source_leaves_answers_at_once_and_comes_back(signed_in, bot, db):
    source = _source(signed_in, bot)
    base = f"{API}/chatbots/{bot}/knowledge-sources"
    assert _found(signed_in, bot)

    assert signed_in.delete(f"{base}/{source}").status_code == 204
    assert signed_in.get(base).json() == []
    assert signed_in.get(f"{API}/knowledge-sources").json() == []
    assert signed_in.get(f"{base}/{source}").status_code == 404
    assert signed_in.delete(f"{base}/{source}").status_code == 404
    assert not _found(signed_in, bot)
    assert work() == []  # not due yet

    restored = signed_in.post(f"{base}/{source}/restore")
    assert (restored.status_code, restored.json()["sync_status"]) == (200, "completed")
    assert _found(signed_in, bot)
    _later(db)
    assert work() == ["trash.remove done"]
    assert _found(signed_in, bot)
    assert signed_in.post(f"{base}/{source}/restore").status_code == 404


def test_after_the_window_source_and_vectors_are_gone(signed_in, bot, db):
    source = _source(signed_in, bot)
    base = f"{API}/chatbots/{bot}/knowledge-sources/{source}"
    signed_in.delete(base)
    _later(db)
    assert work() == ["trash.remove done"]
    assert db.query(KnowledgeSource).count() == 0
    assert KnowledgeEngine().store.count_organization_chunks(
        str(db.query(Organization).one().id)
    ) == 0
    assert signed_in.post(f"{base}/restore").status_code == 404


def test_a_failing_index_is_tried_again(signed_in, bot, db, monkeypatch):
    source = _source(signed_in, bot)
    signed_in.delete(f"{API}/chatbots/{bot}/knowledge-sources/{source}")
    _later(db)
    with monkeypatch.context() as broken:
        broken.setattr(
            KnowledgeEngine, "delete_source_data", lambda *_: (_ for _ in ()).throw(OSError())
        )
        assert work() == ["trash.remove OSError"]
    assert db.query(KnowledgeSource).count() == 1
    _later(db)
    assert work() == ["trash.remove done"]
    assert db.query(KnowledgeSource).count() == 0


def test_an_older_deletion_does_not_remove_a_newer_one(signed_in, bot, db):
    path = f"/chatbots/{bot}/policies"
    policy = _policy(signed_in, path)
    signed_in.delete(f"{API}{path}/{policy}")
    _later(db)
    signed_in.post(f"{API}{path}/{policy}/restore")
    signed_in.delete(f"{API}{path}/{policy}")
    assert work() == ["trash.remove done"]
    assert signed_in.post(f"{API}{path}/{policy}/restore").status_code == 200


def test_a_chatbot_comes_back_with_what_it_had(signed_in, bot, db):
    kept, gone = _source(signed_in, bot), _source(signed_in, bot, "Old prices.")
    _policy(signed_in, f"/chatbots/{bot}/policies")
    visitor = signed_in.post(f"{API}/widget/sessions", json={"chatbot_id": bot}).json()
    signed_in.delete(f"{API}/chatbots/{bot}/knowledge-sources/{gone}")

    assert signed_in.delete(f"{API}/chatbots/{bot}").status_code == 204
    assert signed_in.get(f"{API}/chatbots").json() == []
    assert signed_in.get(f"{API}/knowledge-sources").json() == []
    assert signed_in.post(f"{API}/widget/sessions", json={"chatbot_id": bot}).status_code == 404
    refused = signed_in.post(
        f"{API}/widget/messages",
        json={"content": "hi"},
        headers={"Authorization": f"Bearer {visitor['token']}"},
    )
    assert refused.status_code == 404

    assert signed_in.post(f"{API}/chatbots/{bot}/restore").json()["name"] == "Shop"
    sources = signed_in.get(f"{API}/chatbots/{bot}/knowledge-sources").json()
    assert [s["id"] for s in sources] == [kept]
    assert len(signed_in.get(f"{API}/chatbots/{bot}/policies").json()) == 1


def test_after_the_window_a_chatbot_takes_everything_with_it(signed_in, bot, db):
    _source(signed_in, bot)
    already = _source(signed_in, bot, "Old prices.")
    _policy(signed_in, f"/chatbots/{bot}/policies")
    signed_in.delete(f"{API}/chatbots/{bot}/knowledge-sources/{already}")
    signed_in.delete(f"{API}/chatbots/{bot}")
    _later(db)
    assert set(work()) == {"trash.remove done"}
    assert [db.query(m).count() for m in (Chatbot, KnowledgeSource, Policy)] == [0, 0, 0]
    organization = str(db.query(Organization).one().id)
    assert KnowledgeEngine().store.count_organization_chunks(organization) == 0


def test_a_sync_that_ended_meanwhile_runs_again_after_undo(signed_in, bot, db):
    base = f"{API}/chatbots/{bot}/knowledge-sources"
    source = signed_in.post(base, json={"source_type": "text", "uri": "Refunds take five days."})
    source = source.json()["id"]
    signed_in.post(f"{base}/{source}/sync")
    signed_in.delete(f"{base}/{source}")
    assert work() == ["source.sync done"]  # it found nothing to index
    signed_in.post(f"{base}/{source}/restore")
    assert work() == ["source.sync done"]
    assert signed_in.get(f"{base}/{source}").json()["sync_status"] == "completed"
    assert _found(signed_in, bot)


def test_undo_does_not_go_past_the_plan(signed_in, db):
    bots = [signed_in.post(f"{API}/chatbots", json={"name": "a"}) for _ in range(2)]
    made = [r.json()["id"] for r in bots if r.status_code == 201]
    signed_in.delete(f"{API}/chatbots/{made[0]}")
    while signed_in.post(f"{API}/chatbots", json={"name": "b"}).status_code == 201:
        pass
    assert signed_in.post(f"{API}/chatbots/{made[0]}/restore").status_code == 402


def test_organization_policies_can_be_changed_deleted_and_restored(signed_in, bot):
    policy = _policy(signed_in, "/policies")
    url = f"{API}/policies/{policy}"
    assert signed_in.put(url, json={"name": "New"}).json()["name"] == "New"
    assert signed_in.delete(url).status_code == 204
    assert signed_in.get(f"{API}/policies").json() == []
    assert signed_in.post(f"{url}/restore").json()["name"] == "New"
    # A chatbot's policy is not reachable as one of the organization.
    other = _policy(signed_in, f"/chatbots/{bot}/policies")
    assert signed_in.put(f"{API}/policies/{other}", json={"name": "x"}).status_code == 404
    assert signed_in.delete(f"{API}/policies/{other}").status_code == 404


def test_another_organization_cannot_restore(signed_in, bot, client):
    signed_in.delete(f"{API}/chatbots/{bot}")
    stranger = client.post(
        f"{API}/auth/register", json={"email": "b@example.com", "password": "password-1"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {stranger}"}
    assert client.post(f"{API}/chatbots/{bot}/restore", headers=headers).status_code == 404


def test_removing_an_organization_takes_hidden_rows(signed_in, bot, client, db):
    signed_in.delete(f"{API}/chatbots/{bot}")
    organization = db.query(Organization).one().id
    db.query(User).update({"role": "platform_admin", "mfa_enabled": True})
    db.commit()
    assert signed_in.delete(f"{API}/admin/organizations/{organization}").status_code == 204
    assert db.query(Chatbot).count() == 0


def test_members_are_listed_without_their_secrets(signed_in):
    [member] = signed_in.get(f"{API}/organizations/me/members").json()
    assert (member["email"], member["role"], member["mfa_enabled"]) == (
        "a@example.com", "admin", False,
    )
    assert not {"hashed_password", "totp_secret", "recovery_codes"} & set(member)
