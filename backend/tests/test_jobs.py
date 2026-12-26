import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

import app.core.knowledge.engine as engine_module
from app.core import jobs
from app.core.net import OutboundError
from app.db.session import platform_session
from app.models import BackgroundJob, IdempotencyKey, InboundEvent, KnowledgeSource, Organization
from app.models import User, Webhook
from tests.worker import work


@pytest.fixture
def index(monkeypatch):
    """The search index, as the texts stored per source."""
    stored = {}
    monkeypatch.setattr(
        engine_module.KnowledgeEngine,
        "replace_source",
        lambda self, source_id, org, texts, meta=None: stored.update({str(source_id): texts}),
    )
    monkeypatch.setattr(
        engine_module.KnowledgeEngine,
        "delete_source_data",
        lambda self, source_id: stored.pop(source_id, None),
    )
    return stored


@pytest.fixture
def tenant(client):
    body = {"email": "a@example.com", "password": "Passw0rd!long", "organization_name": "Acme"}
    token = client.post("/api/v1/auth/register", json=body).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}).json()["id"]
    return f"/api/v1/chatbots/{bot}/knowledge-sources"


def _source(client, base, uri="Refunds take five days."):
    return client.post(base, json={"source_type": "text", "uri": uri}).json()["id"]


def _status(client, base, source):
    row = client.get(f"{base}/{source}").json()
    return row["sync_status"], row["sync_error"]


def _due_now(**changes):
    with platform_session() as db:
        db.query(BackgroundJob).filter(BackgroundJob.finished_at.is_(None)).update(
            {"due_at": datetime.now(timezone.utc) - timedelta(seconds=1)} | changes
        )
        db.commit()


def _job():
    with platform_session() as db:
        return db.query(BackgroundJob).one()


# --- Syncs -----------------------------------------------------------------


def test_a_sync_is_queued_once_and_done(client, tenant, index):
    source = _source(client, tenant)
    first = client.post(f"{tenant}/{source}/sync").json()
    again = client.post(f"{tenant}/{source}/sync").json()
    assert (first["status"], again["status"]) == ("dispatched", "already_queued")
    assert first["task_id"] == again["task_id"]
    assert work() == ["source.sync done"]
    assert index == {source: ["Refunds take five days."]}
    assert _status(client, tenant, source) == ("completed", None)
    assert client.post(f"{tenant}/{source}/sync").json()["status"] == "dispatched"


def test_a_sync_cannot_be_queued_while_one_runs(client, tenant, index, monkeypatch):
    source = _source(client, tenant)
    client.post(f"{tenant}/{source}/sync")
    answers = []

    def replace(self, *_):
        answers.append(client.post(f"{tenant}/{source}/sync").status_code)

    monkeypatch.setattr(engine_module.KnowledgeEngine, "replace_source", replace)
    assert work() == ["source.sync done"]
    assert answers == [409]


def test_a_failing_sync_is_retried_and_then_given_up(client, tenant, index, monkeypatch):
    def broken(self, *_):
        raise RuntimeError("password=hunter2 refused")

    monkeypatch.setattr(engine_module.KnowledgeEngine, "replace_source", broken)
    source = _source(client, tenant)
    client.post(f"{tenant}/{source}/sync")
    waits = []
    for _ in range(4):
        assert work() == ["source.sync RuntimeError"]
        row = _job()
        waits.append(row.due_at - datetime.now(timezone.utc).replace(tzinfo=None))
        assert work() == []  # not before its time
        if row.status == "queued":
            assert _status(client, tenant, source)[0] == "pending"
            _due_now()
    assert [round(wait / timedelta(minutes=1)) for wait in waits[:3]] == [
        pytest.approx(1, abs=1),
        pytest.approx(4, abs=1),
        pytest.approx(16, abs=2),
    ]
    row = _job()
    assert (row.status, row.attempts, row.error) == (
        "dead",
        4,
        "RuntimeError: password=hunter2 refused",
    )
    state, reason = _status(client, tenant, source)
    assert state == "failed" and "hunter2" not in reason


def test_a_refused_address_is_not_retried(client, tenant, index, monkeypatch):
    def refused(*_, **__):
        raise OutboundError("Not on the public internet")

    monkeypatch.setattr("app.tasks.embedding_tasks._parse_and_chunk", refused)
    source = _source(client, tenant)
    client.post(f"{tenant}/{source}/sync")
    assert work() == ["source.sync OutboundError"]
    assert _job().status == "dead"
    assert _status(client, tenant, source) == ("failed", "Not on the public internet")


def test_a_source_deleted_during_its_sync_leaves_nothing(client, tenant, index, monkeypatch):
    source = _source(client, tenant)
    client.post(f"{tenant}/{source}/sync")
    store = engine_module.KnowledgeEngine.replace_source

    def delete_then_store(self, *args):
        assert client.delete(f"{tenant}/{source}").status_code == 204
        store(self, *args)

    monkeypatch.setattr(engine_module.KnowledgeEngine, "replace_source", delete_then_store)
    assert work() == ["source.sync done"]
    assert index == {}


def test_one_organization_gets_two_syncs_at_a_time(client, tenant, index, db):
    db.query(Organization).update({"plan": "scale"})
    db.commit()
    for number in range(5):
        client.post(f"{tenant}/{_source(client, tenant, f'text {number}')}/sync")
    published = []
    jobs.relay(lambda job, queue: published.append((job.id, queue)), False)
    assert [queue for _, queue in published] == ["ingestion"] * 2
    assert jobs.relay(published.append, False) == 0  # the others wait for a place
    for expected in (["source.sync done"] * 2, ["source.sync done"]):
        for job_id, _ in published:
            jobs.run(job_id)
        published.clear()
        assert work() == expected  # a finished one lets the next in at once


# --- Delivery and claims ---------------------------------------------------


def test_a_broker_outage_keeps_the_job(client, tenant, index):
    client.post(f"{tenant}/{_source(client, tenant)}/sync")

    def down(*_):
        raise ConnectionError("broker")

    with pytest.raises(ConnectionError):
        jobs.relay(down, add_daily=False)
    assert _job().status == "queued"
    assert work() == ["source.sync done"]


def test_a_repeated_message_does_nothing(client, tenant, index):
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    published = []
    jobs.relay(lambda job, _queue: published.append(job.id), False)
    assert [jobs.run(published[0]) for _ in range(2)] == ["done", "skipped"]


def test_a_lost_message_is_sent_again(client, tenant, index):
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    jobs.relay(lambda *_: None, add_daily=False)
    assert work() == []
    _due_now()
    assert work() == ["source.sync done"]


def test_a_worker_that_lost_its_claim_changes_nothing(client, tenant, index, monkeypatch):
    """It was thought dead, and another worker finished the job."""
    source = _source(client, tenant)
    client.post(f"{tenant}/{source}/sync")
    store = engine_module.KnowledgeEngine.replace_source
    ended = []

    def slow(self, *args):
        store(self, *args)
        if not ended:
            ended.append("first")
            _due_now()
            ended.extend(work())

    monkeypatch.setattr(engine_module.KnowledgeEngine, "replace_source", slow)
    assert work() == ["source.sync lost"]
    assert ended == ["first", "source.sync done"]
    assert _job().attempts == 2


def test_a_job_that_stops_every_worker_is_given_up(client, tenant, index):
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    _due_now(status="running", attempts=4, lease=uuid4())
    assert work() == ["source.sync WorkerLostError"]
    assert _job().status == "dead"


def test_the_claim_is_renewed_while_a_job_runs(client, tenant, index, monkeypatch):
    monkeypatch.setattr(jobs, "RENEWALS_PER_LEASE", 2400)
    client.post(f"{tenant}/{_source(client, tenant)}/sync")

    def slow(self, *_):
        _due_now()
        limit = datetime.now() + timedelta(seconds=5)
        while _job().due_at < datetime.now(timezone.utc).replace(tzinfo=None):
            assert datetime.now() < limit

    monkeypatch.setattr(engine_module.KnowledgeEngine, "replace_source", slow)
    assert work() == ["source.sync done"]


def test_daily_jobs_are_added_once_a_day(monkeypatch):
    now = datetime(2026, 5, 2, 3, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(jobs, "_now", lambda: now)
    done = ["analytics.daily done", "billing.usage done"]
    assert sorted(work(add_daily=True)) == done
    assert work(add_daily=True) == []
    now += timedelta(hours=1)
    assert work(add_daily=True) == ["cleanup done"]
    now += timedelta(days=1)
    assert sorted(work(add_daily=True)) == [*done, "cleanup done"]


def test_cleanup_keeps_what_is_needed(db):
    org = Organization(name="Acme")
    db.add(org)
    db.flush()
    now = datetime.now(timezone.utc)
    for status, days in (("done", 6), ("done", 8), ("dead", 8), ("dead", 31), ("queued", 40)):
        db.add(
            BackgroundJob(
                kind="unknown", payload={}, attempts=0, due_at=now, status=status,
                unique_key=f"{status} {days}",
                finished_at=None if status == "queued" else now - timedelta(days=days),
            )
        )
    for days in (0, 2):
        db.add(
            IdempotencyKey(
                organization_id=org.id, key=str(days), request_hash="x",
                created_at=now - timedelta(days=days),
            )
        )
    for days in (80, 100):
        db.add(
            InboundEvent(
                provider="x", event_id=str(days), received_at=now - timedelta(days=days)
            )
        )
    db.commit()
    jobs.KINDS["cleanup"].run(db, None)
    db.commit()
    assert {key for (key,) in db.query(BackgroundJob.unique_key)} == {
        "done 6", "dead 8", "queued 40",
    }
    assert [key for (key,) in db.query(IdempotencyKey.key)] == ["0"]
    assert [key for (key,) in db.query(InboundEvent.event_id)] == ["80"]


def test_an_admin_lists_and_retries_dead_jobs(client, tenant, index, db):
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    _due_now(status="running", attempts=4)
    work()
    assert client.get("/api/v1/admin/jobs").status_code == 403
    db.query(User).update({"role": "platform_admin", "mfa_enabled": True})
    db.commit()
    [row] = client.get("/api/v1/admin/jobs").json()
    assert row["kind"] == "source.sync" and "WorkerLostError" in row["error"]
    retry = f"/api/v1/admin/jobs/{row['id']}/retry"
    assert client.post(retry).json()["status"] == "queued"
    assert client.post(retry).status_code == 409
    assert work() == ["source.sync done"]


def test_waiting_and_dead_jobs_are_measured(client, tenant, index):
    from app.core.metrics import JOBS, JOBS_OVERDUE, _sample_jobs

    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    _due_now(due_at=datetime.now(timezone.utc) - timedelta(minutes=3))
    _sample_jobs()
    assert (JOBS.labels(status="queued")._value.get(), JOBS_OVERDUE._value.get()) == (1, 1)
    _due_now(status="running", attempts=4)
    work()
    _sample_jobs()
    assert JOBS.labels(status="queued")._value.get() == 0
    assert (JOBS.labels(status="dead")._value.get(), JOBS_OVERDUE._value.get()) == (1, 0)


# --- Outgoing webhooks -----------------------------------------------------


@pytest.fixture
def receiver(monkeypatch):
    """The other side: a list of requests, answered with ``status``."""

    class Receiver:
        status, requests = 200, []

    receiver = Receiver()
    receiver.requests = []

    def answer(request):
        receiver.requests.append(request)
        headers = {"Location": "https://hooks.test/b"} if receiver.status == 302 else {}
        return httpx.Response(receiver.status, headers=headers)

    monkeypatch.setattr("app.core.net.http._transport", lambda: httpx.MockTransport(answer))
    monkeypatch.setattr("app.core.net.http.resolve_public", lambda host, port: ["93.184.216.34"])
    return receiver


def _hook(client, events="sync.completed,sync.failed"):
    r = client.post("/api/v1/webhooks", json={"url": "https://hooks.test/a", "events": events})
    assert r.status_code == 201, r.text
    return r.json()


def test_a_finished_sync_is_announced_with_a_signature(client, tenant, index, receiver):
    hook = _hook(client)
    source = _source(client, tenant)
    client.post(f"{tenant}/{source}/sync")
    assert work() == ["source.sync done"]
    assert work() == ["webhook.deliver done"]
    [sent] = receiver.requests
    event = json.loads(sent.content)
    assert event["type"] == "sync.completed"
    assert event["data"]["source_id"] == source and event["data"]["chunks"] == 1
    # As https://www.standardwebhooks.com describes checking it.
    key = base64.b64decode(hook["secret"].removeprefix("whsec_"))
    signed = f"{sent.headers['webhook-id']}.{sent.headers['webhook-timestamp']}.".encode()
    digest = hmac.new(key, signed + sent.content, hashlib.sha256).digest()
    assert sent.headers["webhook-signature"] == "v1," + base64.b64encode(digest).decode()
    assert sent.headers["webhook-id"] == event["id"]


def test_a_failed_sync_is_announced_once(client, tenant, index, receiver):
    _hook(client, "sync.failed")
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    _due_now(status="running", attempts=4)
    work()
    assert work() == ["webhook.deliver done"]
    assert json.loads(receiver.requests[0].content)["type"] == "sync.failed"


@pytest.mark.parametrize("status", [302, 404, 500])
def test_a_refused_delivery_is_repeated_with_the_same_id(client, tenant, index, receiver, status):
    hook = _hook(client)
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    work()
    receiver.status = status
    work()
    deliveries = f"/api/v1/webhooks/{hook['id']}/deliveries"
    [row] = client.get(deliveries).json()
    assert (row["status"], row["attempts"]) == ("queued", 1) and row["error"]
    receiver.status = 200
    _due_now()
    assert work() == ["webhook.deliver done"]
    [row] = client.get(deliveries).json()
    assert (row["status"], row["attempts"], row["error"]) == ("done", 2, None)
    first, second = receiver.requests
    assert first.content == second.content
    assert first.headers["webhook-id"] == second.headers["webhook-id"] == row["event_id"]


def test_who_gets_no_delivery(client, tenant, index, receiver, db):
    removed, old = _hook(client), _hook(client)
    _hook(client, "sync.failed")
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    client.delete(f"/api/v1/webhooks/{removed['id']}")
    db.query(Webhook).filter(Webhook.secret == old["secret"]).update({"secret": None})
    db.commit()
    assert work() == ["source.sync done"]
    assert work() == [] and receiver.requests == []
    # A webhook registered before signing existed starts with a new secret.
    assert client.post(f"/api/v1/webhooks/{old['id']}/secret").json()["secret"] != old["secret"]
    client.post(f"{tenant}/{_source(client, tenant)}/sync")
    work()
    assert work() == ["webhook.deliver done"]


def test_webhooks_are_checked_and_the_secret_is_shown_once(client, tenant):
    for body in ({"url": "ftp://x.test"}, {"url": "https://x.test", "events": "sync.done"}):
        assert client.post("/api/v1/webhooks", json=body).status_code == 422
    _hook(client)
    [listed] = client.get("/api/v1/webhooks").json()
    assert "secret" not in listed


# --- Idempotency-Key -------------------------------------------------------


def test_a_repeated_request_gets_the_first_answer(client, tenant):
    key = {"Idempotency-Key": "k1"}
    body = {"source_type": "text", "uri": "x"}
    first = client.post(tenant, json=body, headers=key)
    again = client.post(tenant, json=body, headers=key)
    assert (again.status_code, again.json()) == (201, first.json())
    assert again.headers["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in first.headers
    assert len(client.get(tenant).json()) == 1
    assert client.post(tenant, json=body | {"uri": "y"}, headers=key).status_code == 422
    assert client.post(tenant, json=body, headers={"Idempotency-Key": "k2"}).status_code == 201


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/v1/chatbots", {"name": "Second"}),
        ("/api/v1/policies", {"name": "p", "policy_type": "tone", "rules": {}}),
        ("/api/v1/webhooks", {"url": "https://hooks.test/a"}),
    ],
)
def test_routes_that_take_a_key(client, tenant, db, path, body):
    db.query(Organization).update({"plan": "scale"})
    db.commit()
    answers = [client.post(path, json=body, headers={"Idempotency-Key": "k"}) for _ in range(2)]
    assert [r.status_code for r in answers] == [201, 201]
    assert answers[0].json() == answers[1].json()


def test_a_failed_request_does_not_use_up_its_key(client, tenant, db):
    key = {"Idempotency-Key": "k"}
    body = {"name": "Second"}
    assert client.post("/api/v1/chatbots", json=body, headers=key).status_code >= 400  # plan limit
    db.query(Organization).update({"plan": "scale"})
    db.commit()
    assert client.post("/api/v1/chatbots", json=body, headers=key).status_code == 201


def test_a_key_expires_and_belongs_to_one_organization(client, tenant, db):
    key = {"Idempotency-Key": "k"}
    body = {"source_type": "text", "uri": "x"}
    first = client.post(tenant, json=body, headers=key).json()["id"]
    db.query(IdempotencyKey).update(
        {"created_at": datetime.now(timezone.utc) - timedelta(hours=25)}
    )
    db.commit()
    assert client.post(tenant, json=body, headers=key).json()["id"] != first
    other = {"email": "b@example.com", "password": "Passw0rd!long", "organization_name": "B"}
    token = client.post("/api/v1/auth/register", json=other).json()["access_token"]
    mine = client.post(
        "/api/v1/chatbots", json={"name": "B"}, headers=key | {"Authorization": f"Bearer {token}"}
    )
    assert mine.status_code == 201


def test_a_repeated_sync_request_is_the_same_sync(client, tenant, index):
    source = _source(client, tenant)
    key = {"Idempotency-Key": "k"}
    first = client.post(f"{tenant}/{source}/sync", headers=key).json()
    work()
    assert client.post(f"{tenant}/{source}/sync", headers=key).json() == first
    assert work() == []
    with platform_session() as db:
        assert db.query(KnowledgeSource).one().sync_status == "completed"
