"""What happens when models, embeddings, the index or Redis fail.

The provider is a local server that speaks the real protocol over HTTP, so the
client library's own timeouts and retries take part.
"""

import json
import threading
import time
from uuid import uuid4

import pytest
import redis

from app.core.ai import breaker as breaker_module
from app.core.ai.breaker import Breaker
from app.core.ai.errors import AIBudgetError, AIBusyError, AIUnavailableError
from app.core.ai.router import AIRouter
from app.core.ai.slots import _active, answer_slot
from app.core.config import get_settings
from app.core.knowledge.embeddings import EmbeddingService
from app.core.knowledge.engine import KnowledgeEngine
from app.core.pipeline.response_pipeline import ResponsePipeline, sse_wrap
from scripts.fake_provider import FakeProvider

QUESTION = [{"role": "user", "content": "Hello"}]
ORG = str(uuid4())
EMBED = "openai/text-embedding-3-"  # the library checks this name


@pytest.fixture
def provider(monkeypatch):
    with FakeProvider() as server:
        monkeypatch.setenv("OPENAI_API_KEY", "not-a-key")
        monkeypatch.setenv("OPENAI_API_BASE", server.url)
        monkeypatch.setenv("OPENAI_BASE_URL", server.url)
        monkeypatch.setattr(get_settings(), "llm_timeout_seconds", 1.0)
        monkeypatch.setattr(get_settings(), "embedding_timeout_seconds", 1.0)
        yield server


@pytest.fixture
def chain(monkeypatch):
    def use(*names):
        models = [f"openai/{name}" for name in names]
        monkeypatch.setattr("app.core.ai.router.get_fallback_chain", lambda _primary: models)

    return use


class TestModels:
    @pytest.mark.parametrize("fault", ["error", "limited", "hangs"])
    @pytest.mark.parametrize("stream", [False, True])
    def test_the_next_model_answers_after_one_attempt(self, provider, chain, fault, stream):
        chain(fault, "ok")
        router, started = AIRouter(), time.monotonic()
        reply = (
            "".join(router.generate_stream(QUESTION)) if stream else router.generate(QUESTION)
        )
        assert reply == "answer from ok" and router.last_usage["model"] == "openai/ok"
        assert provider.calls[fault] == 1  # the client library would try three times
        assert time.monotonic() - started < 10

    def test_a_failing_model_is_skipped_and_comes_back(self, provider, chain, fake_redis):
        chain("error", "ok")
        for _ in range(breaker_module.FAILURES + 3):
            assert AIRouter().generate(QUESTION) == "answer from ok"
        assert provider.calls["error"] == breaker_module.FAILURES

        provider.behaviour["error"] = "ok"  # repaired
        fake_redis.delete("breaker:openai/error:open")  # OPEN_SECONDS have passed
        assert AIRouter().generate(QUESTION) == "answer from error"
        assert AIRouter().generate(QUESTION) == "answer from error"

    def test_only_one_caller_tries_a_model_that_was_down(self, fake_redis):
        breaker = Breaker("m")
        for _ in range(breaker_module.FAILURES):
            breaker.failed(TimeoutError())
        assert not breaker.allows()
        fake_redis.delete("breaker:m:open")
        assert breaker.allows() and not breaker.allows()
        breaker.failed(TimeoutError())  # one failure is enough now
        assert not breaker.allows()
        fake_redis.delete("breaker:m:open")
        assert breaker.allows()
        breaker.succeeded()
        assert breaker.allows() and breaker.allows()

    def test_a_refused_request_does_not_count_against_the_model(self, provider, chain):
        chain("refuses", "ok")
        for _ in range(breaker_module.FAILURES + 1):
            AIRouter().generate(QUESTION)
        assert provider.calls["refuses"] == breaker_module.FAILURES + 1

    def test_the_deadline_covers_all_models(self, provider, chain, monkeypatch):
        chain("hangs", "hangs", "hangs", "hangs", "hangs", "hangs")
        monkeypatch.setattr(get_settings(), "answer_deadline_seconds", 2.5)
        started = time.monotonic()
        with pytest.raises(AIUnavailableError):
            AIRouter().generate(QUESTION)
        assert time.monotonic() - started < 5
        assert provider.calls["hangs"] < 4

    def test_a_slow_stream_ends_at_the_deadline(self, provider, chain, monkeypatch):
        chain("trickles")
        monkeypatch.setattr(get_settings(), "llm_timeout_seconds", 5.0)
        monkeypatch.setattr(get_settings(), "answer_deadline_seconds", 3.5)
        router, started = AIRouter(), time.monotonic()
        words = list(router.generate_stream(QUESTION))
        assert words and router.last_stream_error
        assert time.monotonic() - started < 7

    def test_a_stream_that_breaks_keeps_what_arrived(self, provider, chain):
        chain("breaks", "ok")
        router = AIRouter()
        assert list(router.generate_stream(QUESTION)) == ["answer "]
        assert router.last_stream_error and provider.calls["ok"] == 0


class TestSearch:
    @pytest.fixture
    def engine(self, monkeypatch):
        monkeypatch.setattr(get_settings(), "mock_llm", True)
        engine = KnowledgeEngine()
        engine.replace_source(uuid4(), ORG, ["Refunds take five days.", "We sell tents."])
        monkeypatch.setattr(get_settings(), "mock_llm", False)
        return engine

    def test_words_are_matched_while_embeddings_are_down(self, engine, provider):
        engine.embedding_service.model = EMBED + "hangs"
        started = time.monotonic()
        texts = [hit["text"] for hit in engine.retrieve("How long do refunds take?", ORG)]
        assert texts[0] == "Refunds take five days." and engine.degraded
        assert time.monotonic() - started < 10 and provider.calls["text-embedding-3-hangs"] == 1

    def test_answers_found_that_way_are_not_kept(self, engine, provider, chain):
        chain("ok")
        engine.embedding_service.model = EMBED + "error"
        for session in ("a", "b"):
            reply = ResponsePipeline(knowledge_engine=engine).run("refunds?", session, ORG)
            assert reply["cached"] is False

    def test_an_unreachable_index_is_not_an_empty_one(self, engine, provider, chain, monkeypatch):
        chain("ok")
        engine.embedding_service.model = EMBED + "ok"

        def down(*_args, **_kwargs):
            raise ConnectionError("index")

        for name in ("query_points", "scroll", "collection_exists"):
            monkeypatch.setattr(engine.store.client, name, down)
        with pytest.raises(AIUnavailableError):
            ResponsePipeline(knowledge_engine=engine).run("refunds?", "s", ORG)
        assert provider.calls["text-embedding-3-ok"] == 1  # the embedding; no answer without documents

    def test_a_used_up_budget_is_reported_as_such(self, engine, monkeypatch):
        monkeypatch.setattr(get_settings(), "ai_daily_budget_usd", 0.0)
        with pytest.raises(AIBudgetError):
            engine.retrieve("refunds?", ORG)

    def test_a_repeated_question_is_embedded_once_per_organization(self, provider):
        service = EmbeddingService(EMBED + "ok", 8)
        first = service.embed_query("refunds?", ORG)
        assert service.embed_query("refunds?", ORG) == pytest.approx(first)
        assert provider.calls["text-embedding-3-ok"] == 1
        service.embed_query("refunds?", str(uuid4()))
        assert provider.calls["text-embedding-3-ok"] == 2


def test_chat_goes_on_without_redis(provider, chain, monkeypatch, fake_redis):
    chain("ok")
    monkeypatch.setattr(get_settings(), "embedding_model", EMBED + "ok")
    attempts = []

    def down(*_args, **_kwargs):
        attempts.append(1)
        raise redis.ConnectionError("down")

    monkeypatch.setattr(fake_redis, "execute_command", down)
    monkeypatch.setattr(fake_redis, "pipeline", down)
    assert ResponsePipeline().run("Hello?", "s", ORG)["reply"] == "answer from ok"
    assert len(attempts) == 1  # not once for each lookup


class TestSlots:
    def test_one_organization_cannot_take_every_place(self, monkeypatch):
        monkeypatch.setattr(get_settings(), "max_concurrent_answers", 3)
        monkeypatch.setattr(get_settings(), "max_concurrent_answers_per_org", 2)
        with answer_slot("a"), answer_slot("a"):
            with pytest.raises(AIBusyError), answer_slot("a"):
                pass
            with answer_slot("b"), pytest.raises(AIBusyError), answer_slot("c"):
                pass
        assert not _active

    def test_a_streaming_answer_holds_its_place_until_the_end(self, client, monkeypatch):
        tokens = client.post(
            "/api/v1/auth/register",
            json={"email": "o@example.com", "password": "testpass123", "organization_name": "O"},
        ).json()
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()["id"]
        visitor = client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json()
        monkeypatch.setattr(get_settings(), "max_concurrent_answers_per_org", 1)
        writing, finish = threading.Event(), threading.Event()

        def slow(_self, _messages):
            yield "first "
            writing.set()
            finish.wait(20)
            yield "second"

        monkeypatch.setattr(AIRouter, "generate_stream", slow)
        monkeypatch.setattr(get_settings(), "mock_llm", True)

        def ask():
            return client.post(
                "/api/v1/widget/messages/stream",
                json={"content": "Hi"},
                headers={"Authorization": f"Bearer {visitor['token']}"},
            )

        replies = []
        thread = threading.Thread(target=lambda: replies.append(ask()))
        thread.start()
        try:
            assert writing.wait(20)
            refused = ask()
            assert refused.status_code == 503 and refused.json()["code"] == "busy"
            assert refused.headers["Retry-After"] == "5"
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
        finally:
            finish.set()
            thread.join(20)
        assert "first second" in replies[0].text
        assert ask().status_code == 200 and not _active


def test_an_outage_reaches_the_visitor_as_an_error(client, provider, chain):
    chain("error")

    def events():
        yield from AIRouter().generate_stream(QUESTION)

    (frame,) = sse_wrap(events())
    assert json.loads(frame[6:])["code"] == "unavailable"
