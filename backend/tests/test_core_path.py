"""The main path: index a source, ask a question, get an answer from that source.

Qdrant runs in memory and embeddings are the offline ones, so the store code is
real. Model replies are canned: these tests show what the model is given, not
how it behaves.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.ai.errors import AIUnavailableError
from app.core.memory.session_memory import SessionMemory
from app.core.config import get_settings
from app.core.knowledge.engine import KnowledgeEngine
from app.core.pipeline.response_pipeline import ResponsePipeline
from app.models import BackgroundJob, Chatbot, KnowledgeSource, LLMUsage, Message
from app.tasks import embedding_tasks
from tests.worker import work


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(
        "app.core.knowledge.embeddings.settings",
        get_settings().model_copy(update={"mock_llm": True}),
    )
    return KnowledgeEngine()


@pytest.fixture
def model(monkeypatch):
    """Records each request to the provider and answers from ``replies``."""
    calls = SimpleNamespace(requests=[], replies=["Refunds take five days."])

    def complete(**request):
        calls.requests.append(request)
        reply = calls.replies[min(len(calls.requests), len(calls.replies)) - 1]
        if request.get("stream"):
            delta = SimpleNamespace(content=reply)
            return iter([SimpleNamespace(choices=[SimpleNamespace(delta=delta)])])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))], usage=None
        )

    monkeypatch.setattr("app.core.ai.router.litellm_completion", complete)
    return calls


def _texts(engine, question, org, bot=None):
    return [r["text"] for r in engine.retrieve(question, org, bot)]


class TestIndex:
    def test_sources_of_different_tenants_coexist(self, engine):
        org_a, org_b = str(uuid4()), str(uuid4())
        engine.replace_source(uuid4(), org_a, ["alpha one", "alpha two"])
        engine.replace_source(uuid4(), org_a, ["alpha three"])
        engine.replace_source(uuid4(), org_b, ["beta one", "beta two", "beta three"])
        assert sorted(_texts(engine, "alpha", org_a)) == ["alpha one", "alpha three", "alpha two"]
        assert len(_texts(engine, "alpha", org_b)) == 3
        assert all("beta" in t for t in _texts(engine, "alpha", org_b))

    def test_syncing_again_adds_nothing_and_embeds_only_new_text(self, engine, monkeypatch):
        source, org = uuid4(), str(uuid4())
        engine.replace_source(source, org, ["one", "two", "two"])
        embedded = []
        real = engine.embedding_service.embed_texts
        monkeypatch.setattr(
            engine.embedding_service, "embed_texts", lambda t, org: embedded.extend(t) or real(t)
        )
        engine.replace_source(source, org, ["one", "two", "two"])
        assert embedded == []
        engine.replace_source(source, org, ["zero", "one", "two"])
        assert embedded == ["zero"]
        assert sorted(_texts(engine, "one", org)) == ["one", "two", "zero"]

    def test_removed_text_and_deleted_sources_disappear(self, engine):
        source, org = uuid4(), str(uuid4())
        engine.replace_source(source, org, ["old price", "address"])
        engine.replace_source(source, org, ["address"])
        assert _texts(engine, "price", org) == ["address"]
        engine.replace_source(source, org, [])
        assert _texts(engine, "price", org) == []

    def test_keyword_fallback_stays_within_the_tenant(self, engine, monkeypatch):
        org_a, org_b = str(uuid4()), str(uuid4())
        engine.replace_source(uuid4(), org_a, ["secret plan of a"])
        engine.replace_source(uuid4(), org_b, ["public plan of b"])

        def broken(*_a, **_k):
            raise RuntimeError("search is down")

        monkeypatch.setattr(engine.store.client, "query_points", broken)
        assert _texts(engine, "plan", org_b) == ["public plan of b"]

    def test_search_without_an_organization_is_refused(self, engine):
        with pytest.raises(ValueError):
            engine.store.search("anything")


class TestAnswer:
    ORG = "11111111-1111-1111-1111-111111111111"

    def _ask(self, engine, question, bot="bot-1", session="s1", **kwargs):
        return ResponsePipeline(knowledge_engine=engine).run(
            question, session, self.ORG, bot, **kwargs
        )

    def test_the_model_gets_the_question_and_the_context(self, engine, model):
        engine.replace_source(uuid4(), self.ORG, ["Refunds take five days."], {"chatbot_id": "bot-1"})
        self._ask(engine, "How long do refunds take?")
        messages = model.requests[0]["messages"]
        assert messages[-1] == {"role": "user", "content": "How long do refunds take?"}
        assert any("Refunds take five days." in m["content"] for m in messages[:-1])

    def test_the_question_does_not_depend_on_redis(self, engine, model):
        pipeline = ResponsePipeline(knowledge_engine=engine)
        for memory in (pipeline.session_memory, pipeline.knowledge_memory, pipeline.opt_memory):
            memory.client = None
        pipeline.run("Any question?", "s", self.ORG)
        assert model.requests[0]["messages"][-1]["content"] == "Any question?"

    def test_a_retry_keeps_the_context(self, engine, model):
        engine.replace_source(uuid4(), self.ORG, ["Refunds take five days."], {"chatbot_id": "bot-1"})
        model.replies = ["Bananas originally come from Southeast Asia, scientists believe.", "Five days."]
        assert self._ask(engine, "Refunds?")["reply"] == "Five days."
        assert "Refunds take five days." in str(model.requests[1]["messages"])

    def test_the_chatbot_tier_chooses_the_model(self, engine, model):
        settings = get_settings()
        self._ask(engine, "q", behaviour="fast")
        self._ask(engine, "q", session="s2", behaviour="accurate")
        assert [r["model"] for r in model.requests] == [
            settings.fast_llm_model,
            settings.accurate_llm_model,
        ]

    def test_answers_are_cached_per_chatbot_and_policy(self, engine, model):
        model.replies = ["one", "two", "three"]
        policy = SimpleNamespace(policy_type="content_filter", rules={"blocked_terms": ["x"]})
        assert self._ask(engine, "q", "bot-1", "s1")["reply"] == "one"
        assert self._ask(engine, "q", "bot-1", "s2")["cached"] is True
        assert self._ask(engine, "q", "bot-2", "s3")["reply"] == "two"
        assert self._ask(engine, "q", "bot-1", "s4", policies=[policy])["reply"] == "three"

    def test_a_follow_up_is_not_answered_from_the_cache(self, engine, model):
        model.replies = ["one", "two", "three"]
        self._ask(engine, "and for teams?", session="s1")
        self._ask(engine, "first", session="s2")
        assert self._ask(engine, "and for teams?", session="s2")["reply"] == "three"

    def test_an_outage_is_not_an_answer(self, engine, monkeypatch):
        def down(**_):
            raise RuntimeError("provider is down")

        monkeypatch.setattr("app.core.ai.router.litellm_completion", down)
        for _ in range(2):
            with pytest.raises(AIUnavailableError):
                self._ask(engine, "q", session="s1")
        assert SessionMemory().get_history("s1") == []


def _register(client):
    tokens = client.post(
        "/api/v1/auth/register",
        json={"email": "o@example.com", "password": "testpass123", "organization_name": "O"},
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()
    return headers, bot["id"]


def test_source_to_widget_answer_and_back(client, db, engine, model):
    headers, bot = _register(client)
    base = f"/api/v1/chatbots/{bot}/knowledge-sources"
    source = client.post(
        base, json={"source_type": "text", "uri": "Refunds take five days."}, headers=headers
    ).json()
    result = embedding_tasks.process_knowledge_source.apply(args=[source["id"]]).get()
    assert result == {"status": "completed", "chunks": 1}

    visitor = client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json()
    auth = {"Authorization": f"Bearer {visitor['token']}"}
    # Exactly what widget/src/components/ChatWidget.tsx sends.
    reply = client.post(
        "/api/v1/widget/messages/stream",
        json={"content": "How long do refunds take?", "metadata": {}},
        headers=auth,
    )
    assert reply.status_code == 200, reply.text
    assert "Refunds take five days." in reply.text
    assert "Refunds take five days." in str(model.requests[0]["messages"])
    assert [m.role for m in db.query(Message).order_by(Message.created_at)] == ["user", "assistant"]
    assert db.query(LLMUsage).count() == 1

    assert client.delete(f"{base}/{source['id']}", headers=headers).status_code == 204
    assert client.get(base, headers=headers).json() == []
    db.query(BackgroundJob).update({"due_at": datetime.now(timezone.utc)})
    db.commit()
    assert work() == ["trash.remove done"]  # the time for undoing it is over
    assert db.query(KnowledgeSource).count() == 0
    assert _texts(engine, "refunds", str(db.query(Chatbot).one().organization_id)) == []


def test_widget_token_only_works_for_its_own_session(client, engine, model):
    _, bot = _register(client)
    first, second = (
        client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json() for _ in range(2)
    )
    r = client.post(
        "/api/v1/widget/messages",
        json={"content": "hi", "session_id": second["session_id"]},
        headers={"Authorization": f"Bearer {first['token']}"},
    )
    assert r.status_code == 403


def test_widget_session_with_a_malformed_chatbot_id_is_a_422(client):
    assert client.post("/api/v1/widget/sessions", json={"chatbot_id": "x"}).status_code == 422


def test_organization_can_be_updated(client):
    headers, _ = _register(client)
    r = client.put("/api/v1/organizations/me", json={"name": "New name"}, headers=headers)
    assert (r.status_code, r.json()["name"]) == (200, "New name")
