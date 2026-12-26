"""Real Celery workers on a real broker, one of them killed in the middle of a job.

Skipped unless TEST_BROKER_URL names a RabbitMQ or Redis that may be written to.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import text

from app.core.webhooks import new_secret
from app.db.session import org_session, platform_session
from app.models import BackgroundJob, Chatbot, KnowledgeSource, Organization, Webhook
from app.tasks.embedding_tasks import request_sync
from tests.postgres.conftest import BACKEND, DIMENSION

BROKER = os.environ.get("TEST_BROKER_URL")
pytestmark = pytest.mark.skipif(not BROKER, reason="TEST_BROKER_URL is not set")
SOURCES = 5


@pytest.fixture
def site():
    """Pages to index, and the receiver of the webhooks. Its first page never loads."""

    class Site(BaseHTTPRequestHandler):
        pages, events, first = Counter(), [], threading.Event()

        def do_GET(self):
            hang = not self.pages
            self.pages[self.path] += 1
            if hang:
                self.first.set()
                time.sleep(60)  # until its reader is killed
                return
            self._answer(b"Text of " + self.path.encode())

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.events.append(json.loads(body))
            self._answer(b"")

        def _answer(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.daemon_threads = True
    server.block_on_close = False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Site.url = f"http://127.0.0.1:{server.server_port}"
    yield Site
    server.shutdown()


@pytest.fixture
def start_worker(database, tmp_path):
    running = []
    env = {
        **os.environ,
        "DATABASE_URL": database.app_url.render_as_string(hide_password=False),
        "CELERY_BROKER_URL": BROKER,
        "CELERY_RESULT_BACKEND": "",
        "PGVECTOR_ENABLED": "true",
        "QDRANT_ENABLED": "false",
        "REDIS_MEMORY_ENABLED": "false",
        "EMBEDDING_DIMENSION": str(DIMENSION),
        "MOCK_LLM": "true",
        "OUTBOUND_ALLOW_PRIVATE_HOSTS": '["127.0.0.1"]',
        "JOB_LEASE_SECONDS": "4",
    }
    # Windows has no fork; there the pool is the worker itself.
    pool = ["--pool", "solo"] if sys.platform == "win32" else ["--concurrency", "2"]

    def start():
        log = open(tmp_path / f"worker{len(running)}.log", "w")
        worker = subprocess.Popen(
            [sys.executable, "-m", "celery", "-A", "app.celery_app", "worker", "-l", "info", *pool],
            cwd=BACKEND, env=env, stdout=log, stderr=log, start_new_session=True,
        )
        running.append(worker)
        return worker

    yield start
    for worker in running:
        _kill(worker)
    for log in sorted(tmp_path.glob("*.log")):
        print(f"--- {log.name}\n{log.read_text(errors='replace')[-6000:]}")


def _kill(worker):
    """At once and with its children, as when a container or machine is lost."""
    if worker.poll() is None:
        if sys.platform == "win32":
            worker.kill()
        else:
            os.killpg(worker.pid, signal.SIGKILL)
        worker.wait(10)


def _wait(condition, seconds=60):
    limit = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < limit, "timed out"
        time.sleep(0.2)


def test_a_killed_worker_loses_and_repeats_nothing(site, start_worker):
    with platform_session() as db:
        org = Organization(name="Acme", plan="scale")
        db.add(org)
        db.commit()
        org_id = org.id
    with org_session(org_id) as db:
        bot = Chatbot(name="Bot", organization_id=org_id)
        db.add(bot)
        db.add(Webhook(organization_id=org_id, url=f"{site.url}/hook", secret=new_secret()))
        db.flush()
        for number in range(SOURCES):
            source = KnowledgeSource(
                organization_id=org_id, chatbot_id=bot.id,
                source_type="url", uri=f"{site.url}/{number}",
            )
            db.add(source)
            db.flush()
            request_sync(db, source)
        db.commit()

    first = start_worker()
    assert site.first.wait(30), "no worker began"
    _kill(first)
    killed_at = time.monotonic()
    with platform_session() as db:
        assert db.query(BackgroundJob).filter(BackgroundJob.status == "running").count() >= 1
    start_worker()

    def finished():
        with platform_session() as db:
            return (
                db.query(BackgroundJob)
                .filter(BackgroundJob.organization_id == org_id, BackgroundJob.status == "done")
                .count()
                == 2 * SOURCES  # the syncs and their announcements
            )

    _wait(finished)
    print(f"everything done {time.monotonic() - killed_at:.1f} s after the kill")
    with platform_session() as db:
        assert [s for (s,) in db.query(KnowledgeSource.sync_status)] == ["completed"] * SOURCES
        attempts = dict(
            db.query(BackgroundJob.subject_id, BackgroundJob.attempts)
            .filter(BackgroundJob.kind == "source.sync")
            .all()
        )
        chunks = db.execute(text("SELECT count(*) FROM knowledge_vectors")).scalar()
    assert max(attempts.values()) == 2  # the one that was killed
    assert chunks == SOURCES
    announced = Counter(event["data"]["source_id"] for event in site.events)
    assert len(announced) == SOURCES and set(announced.values()) == {1}


def test_the_queue_depth_is_read_from_the_broker(monkeypatch):
    from app.celery_app import QUEUES
    from app.core import metrics
    from app.core.config import get_settings

    changed = get_settings().model_copy(update={"celery_broker_url": BROKER})
    monkeypatch.setattr(metrics, "get_settings", lambda: changed)
    metrics._sample_queue_depths()
    for queue in QUEUES:
        assert metrics.CELERY_QUEUE_DEPTH.labels(queue=queue)._value.get() == 0
