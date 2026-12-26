"""What SQLite cannot show: several relays, workers and requests at once."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core import jobs
from app.db.session import SessionLocal, org_session, platform_session
from app.models import BackgroundJob, Chatbot, Organization
from app.tasks.embedding_tasks import request_sync
from app.models import KnowledgeSource


@pytest.fixture
def counted():
    """A job kind that counts its runs."""
    runs = []

    @jobs.job("test.count", "celery")
    def count(_db, job):
        runs.append(job.id)

    yield runs
    del jobs.KINDS["test.count"]


def _together(times, action):
    start = threading.Barrier(times)

    def one(number):
        start.wait()
        return action(number)

    with ThreadPoolExecutor(times) as pool:
        return list(pool.map(one, range(times)))


def _organization(name="Acme"):
    with platform_session() as db:
        org = Organization(name=name, plan="scale")
        db.add(org)
        db.commit()
        return org.id


def test_relays_and_workers_at_once_do_each_job_once(counted):
    org = _organization()
    with org_session(org) as db:
        for _ in range(20):
            jobs.enqueue(db, "test.count", {}, organization_id=org)
        db.commit()
    published = []
    _together(4, lambda _: jobs.relay(lambda job, _q: published.append(job.id), False))
    assert len(published) == len(set(published)) == 20
    results = _together(8, lambda _: [jobs.run(job_id) for job_id in published])
    assert len(counted) == 20
    assert sum(result == "done" for one in results for result in one) == 20


def test_a_message_that_overtakes_the_commit_is_not_lost(counted):
    """The worker may get the id before the relay has committed."""
    with platform_session() as db:
        jobs.enqueue(db, "test.count", {})
        db.commit()
    with ThreadPoolExecutor(1) as pool:
        early = []

        def publish(job, _queue):
            early.append(pool.submit(jobs.run, job.id))
            assert not early[0].done()

        jobs.relay(publish, add_daily=False)
        assert early[0].result(10) == "done"


def test_a_source_gets_one_sync_however_many_ask():
    org = _organization()
    with org_session(org) as db:
        bot = Chatbot(name="Bot", organization_id=org)
        db.add(bot)
        db.flush()
        source = KnowledgeSource(
            organization_id=org, chatbot_id=bot.id, source_type="text", uri="x"
        )
        db.add(source)
        db.commit()
        source_id = source.id

    def ask(_):
        with org_session(org) as db:
            queued = request_sync(db, db.get(KnowledgeSource, source_id))
            db.commit()
            return queued is not None

    assert sum(_together(6, ask)) == 1


def test_copies_of_a_request_at_once_make_one_row(client):
    body = {"email": "a@example.com", "password": "Passw0rd!long", "organization_name": "Acme"}
    token = client.post("/api/v1/auth/register", json=body).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "k"}
    answers = _together(
        5, lambda _: client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers)
    )
    assert {r.status_code for r in answers} == {201}
    assert len({r.json()["id"] for r in answers}) == 1
    with platform_session() as db:
        assert db.query(Chatbot).count() == 1


def test_an_organization_cannot_see_or_add_jobs_of_another():
    mine, other = _organization("a"), _organization("b")
    with org_session(mine) as db:
        jobs.enqueue(db, "cleanup", {}, organization_id=mine)
        db.commit()
    with org_session(other) as db:
        assert db.query(BackgroundJob).count() == 0
        with pytest.raises(Exception, match="row-level security"):
            jobs.enqueue(db, "cleanup", {}, organization_id=mine)
    with SessionLocal() as db:
        assert db.query(BackgroundJob).count() == 0
