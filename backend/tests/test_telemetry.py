"""Logs, error reports and traces: joined by one id, without secrets or customers' words."""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import jobs
from app.core.logging_config import JSONLogFormatter, log_context, note, redact
from app.core.telemetry import clean_event

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def lines(monkeypatch):
    """Everything logged during the test, as the JSON that would be printed."""
    found, formatter = [], JSONLogFormatter()

    class Keep(logging.Handler):
        def emit(self, record):
            found.append(json.loads(formatter.format(record)))

    handler = Keep()
    root = logging.getLogger()
    monkeypatch.setattr(root, "level", logging.INFO)
    root.manager._clear_cache()
    root.addHandler(handler)
    yield found
    root.removeHandler(handler)
    root.manager._clear_cache()


@pytest.mark.parametrize(
    "text, secret",
    [
        ("could not connect to postgresql://scout:hunter2pass@db:5432/x", "hunter2pass"),
        ("redis://:hunter2pass@cache:6379", "hunter2pass"),
        ("Authorization: Bearer abcdef0123456789", "abcdef0123456789"),
        ("key sk-proj-abcdefghij0123456789", "abcdefghij0123456789"),
        ("{'password': 'hunter2pass', 'a': 1}", "hunter2pass"),
        ("GET /cb?token=hunter2pass&x=1", "hunter2pass"),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl", "eyJzdWIiOiIxIn0"),
    ],
)
def test_secrets_are_not_logged(text, secret):
    assert secret not in redact(text)


def test_ordinary_text_is_logged_as_it_is():
    text = "Job 3f1c was taken over; 12 tokens used at http://qdrant:6333/collections"
    assert redact(text) == text


def test_one_id_joins_the_answer_and_every_line_of_the_request(client, lines):
    r = client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "password-1"}
    )
    me = client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Trace-ID": "from-the-proxy-1",
        },
    )
    assert me.headers["X-Trace-ID"] == "from-the-proxy-1"
    line = next(x for x in lines if x.get("path") == "/api/v1/auth/me")
    assert line["trace_id"] == "from-the-proxy-1"
    assert line["organization_id"] == me.json()["organization_id"]
    assert "scout-loki" in line["grafana_link"]


def test_an_id_that_could_forge_a_line_is_replaced(client):
    given = 'x" OR 1=1 --'
    assert client.get("/health", headers={"X-Trace-ID": given}).headers["X-Trace-ID"] != given


def test_a_job_is_logged_where_it_was_added_and_where_it_ran(client, db, lines, monkeypatch):
    def noisy(_db, _job):
        logging.getLogger("work").info("working")

    monkeypatch.setitem(
        jobs.KINDS, "noisy", jobs.Kind("noisy", noisy, "celery", 1, (), None, False, None)
    )
    with log_context(trace_id="t-1"):
        job_id = jobs.enqueue(db, "noisy", {})
        db.commit()
    jobs.relay(lambda *_: None, add_daily=False)
    assert jobs.run(job_id) == "done"
    added = next(x for x in lines if x["message"] == "job_added")
    ran = next(x for x in lines if x["message"] == "working")
    assert added["trace_id"] == "t-1"
    assert added["job_id"] == ran["job_id"] == str(job_id)
    assert ran["job_kind"] == "noisy"


def test_note_outside_a_request_does_nothing():
    note(organization_id="x")


def test_an_error_report_holds_no_customer_text():
    event = {
        "request": {
            "method": "POST",
            "url": "https://api/x?token=abc",
            "data": {"content": "my illness"},
            "headers": {"Authorization": "Bearer abc"},
            "cookies": {"a": "b"},
        },
        "exception": {"values": [{"type": "ValueError", "value": "bad reply\nmy illness"}]},
        "logentry": {"message": "Could not read %s", "params": ["my illness"]},
        "breadcrumbs": {"values": [{"message": "my illness"}]},
        "extra": {"body": "my illness"},
    }
    with log_context(trace_id="t-1", organization_id="o-1"):
        sent = clean_event(event, {})
    assert "my illness" not in str(sent) and "abc" not in str(sent)
    assert sent["exception"]["values"][0]["value"] == "bad reply"
    assert sent["tags"] == {"trace_id": "t-1", "organization_id": "o-1"}


# Both libraries change the process they run in, so each gets its own.
CHILD = """
import json, os, sys
import fakeredis, redis
redis.from_url = lambda *a, **k: fakeredis.FakeRedis()
sent = []
"""

ERRORS = """
from sentry_sdk.transport import Transport
import sentry_sdk
class Keep(Transport):
    def capture_envelope(self, envelope):
        sent.extend(i.payload.json for i in envelope.items if i.type == "event")
import app.main as main
from app.core.telemetry import setup_error_reports
assert setup_error_reports(transport=Keep())
from fastapi import Body
from fastapi.testclient import TestClient
@main.app.post("/boom")
def boom(body: dict = Body()):
    secret_words = body["content"]
    raise ValueError("no answer\\n" + secret_words)
r = TestClient(main.app, raise_server_exceptions=False).post("/boom", json={"content": "my illness"})
assert r.status_code == 500
print(json.dumps(sent))
"""

TRACES = """
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry import trace
import app.main as main
from app.db.base import Base
from app.db.session import engine
Base.metadata.create_all(engine)
from app.core.telemetry import setup_traces
keep = InMemorySpanExporter()
assert setup_traces("scout-api", main.app, keep)
from fastapi.testclient import TestClient
r = TestClient(main.app).post("/api/v1/auth/login", json={"email": "my-illness@example.com", "password": "x"})
trace.get_tracer_provider().force_flush()
print(json.dumps({
    "id": r.headers["X-Trace-ID"],
    "spans": [[s.name, format(s.context.trace_id, "032x"), dict(s.attributes)] for s in keep.get_finished_spans()],
}, default=str))
"""


def _child(code, tmp_path, **env):
    done = subprocess.run(
        [sys.executable, "-c", CHILD + code],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{(tmp_path / 'x.db').as_posix()}", **env},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_an_unhandled_error_is_reported_without_the_request_body(tmp_path):
    [event] = _child(ERRORS, tmp_path, SENTRY_DSN="http://key@localhost:1/1", RELEASE="abc1234")
    assert event["exception"]["values"][-1]["type"] == "ValueError"
    assert event["release"] == "abc1234"
    assert event["tags"]["trace_id"]
    assert "my illness" not in json.dumps(event)


def test_a_request_is_traced_down_to_its_statements(tmp_path):
    seen = _child(TRACES, tmp_path)
    assert {trace_id for _, trace_id, _ in seen["spans"]} == {seen["id"]}
    names = [name for name, _, _ in seen["spans"]]
    assert "POST /api/v1/auth/login" in names
    assert any(name.upper().startswith("SELECT") for name in names)
    assert "my-illness" not in json.dumps(seen)
