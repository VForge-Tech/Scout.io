"""The daily ceiling on model spending. Providers are replaced; Redis is a fake."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
import redis

from app.core.ai.budget import Reservation, reserve
from app.core.ai.errors import AIBudgetError, AIUnavailableError
from app.core.ai.router import AIRouter
from app.core.config import get_settings
from app.core.knowledge.embeddings import EmbeddingService
from app.core.pipeline.response_pipeline import sse_wrap

MODEL = "gemini/gemini-3.5-flash-lite"
QUESTION = [{"role": "user", "content": "Hello"}]


@pytest.fixture
def budget(monkeypatch):
    def set_to(dollars):
        monkeypatch.setattr(get_settings(), "ai_daily_budget_usd", dollars)

    set_to(1.0)
    return set_to


def _spent(fake_redis) -> int:
    keys = fake_redis.keys("ai-spend:*")
    return int(fake_redis.get(keys[0])) if keys else 0


def _usage(prompt, completion):
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=None)


def _answer(text="ok", usage=None):
    message = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def _provider(**kwargs):
    return patch("app.core.ai.router.litellm_completion", **kwargs)


def test_without_a_budget_nothing_is_counted(fake_redis):
    reserve(MODEL, ["x"], 1000)
    assert _spent(fake_redis) == 0


def test_the_estimate_is_replaced_by_the_real_cost(budget, fake_redis):
    held = reserve(MODEL, ["Hello"], 1000)
    assert isinstance(held, Reservation) and _spent(fake_redis) == held.micros > 2500
    held.settle(_usage(1000, 100))
    assert _spent(fake_redis) == 550  # 1000 * $0.30/M + 100 * $2.50/M


def test_a_missing_report_keeps_the_estimate(budget, fake_redis):
    held = reserve(MODEL, ["Hello"], 1000)
    held.settle(None)
    assert _spent(fake_redis) == held.micros


def test_calls_stop_at_the_ceiling(budget, fake_redis):
    budget(0.01)
    accepted = 0
    with pytest.raises(AIBudgetError, match="00:00 UTC") as refused:
        for _ in range(100):
            reserve(MODEL, ["Hello"], 1000)
            accepted += 1
    assert accepted == 3
    assert _spent(fake_redis) <= 10_000
    assert 0 < refused.value.retry_after <= 86_401


def test_the_provider_is_not_called_over_budget(budget):
    budget(0.0)
    with _provider() as provider:
        with pytest.raises(AIBudgetError):
            AIRouter().generate(QUESTION)
        with pytest.raises(AIBudgetError):
            list(AIRouter().generate_stream(QUESTION))
    with patch("app.core.knowledge.embeddings.litellm_embedding") as embedding:
        with pytest.raises(AIBudgetError):
            EmbeddingService().embed_text("Hello")
    provider.assert_not_called()
    embedding.assert_not_called()


@pytest.mark.parametrize("broken", ["down", "not configured"])
def test_without_redis_calls_are_refused(budget, fake_redis, monkeypatch, broken):
    if broken == "down":

        def fail(*_args, **_kwargs):
            raise redis.ConnectionError("down")

        monkeypatch.setattr(fake_redis, "pipeline", fail)
    else:
        monkeypatch.setattr(get_settings(), "redis_url", "")
    with _provider() as provider, pytest.raises(AIBudgetError, match="cannot be checked"):
        AIRouter().generate(QUESTION)
    provider.assert_not_called()


def test_a_refused_request_is_free_and_a_timeout_is_not(budget, fake_redis):
    class ProviderError(Exception):
        def __init__(self, status_code):
            self.status_code = status_code

    with _provider(side_effect=ProviderError(429)), pytest.raises(AIUnavailableError):
        AIRouter().generate(QUESTION)
    assert _spent(fake_redis) == 0
    with _provider(side_effect=ProviderError(408)), pytest.raises(AIUnavailableError):
        AIRouter().generate(QUESTION)
    assert _spent(fake_redis) > 0


def test_an_answer_costs_what_the_provider_reports(budget, fake_redis, monkeypatch):
    monkeypatch.setattr("app.core.ai.router.get_fallback_chain", lambda _primary: [MODEL])
    with _provider(return_value=_answer(usage=_usage(1000, 100))):
        assert AIRouter().generate(QUESTION) == "ok"
    assert _spent(fake_redis) == 550


def test_a_streamed_answer_is_settled_from_its_last_chunk(budget, fake_redis, monkeypatch):
    """Through the real LiteLLM stream code, with its built-in canned provider."""
    import litellm

    monkeypatch.setattr("app.core.ai.router.get_fallback_chain", lambda _primary: [MODEL])

    def canned(**kwargs):
        return litellm.completion(**kwargs, mock_response="Free above 1,999 rupees.")

    router = AIRouter()
    with _provider(side_effect=canned):
        assert "".join(router.generate_stream(QUESTION)) == "Free above 1,999 rupees."
    tokens = router.last_usage
    assert tokens["prompt_tokens"] > 0
    assert 0 < _spent(fake_redis) < 200


def test_a_stream_reports_the_failure(budget):
    def events():
        yield {"type": "meta"}
        reserve(MODEL, ["Hello"], 10**9)

    frames = list(sse_wrap(events()))
    assert len(frames) == 2 and '"code": "ai_budget"' in frames[1]


def test_the_api_answers_503(budget, client, monkeypatch):
    r = client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "testpass123"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    bot = client.post("/api/v1/chatbots", json={"name": "b"}, headers=headers).json()["id"]
    budget(0.0)
    r = client.post(f"/api/v1/developer/test-chatbot/{bot}", headers=headers)
    assert r.status_code == 503 and r.json()["code"] == "ai_budget"
    assert int(r.headers["Retry-After"]) > 0


def test_one_organization_cannot_spend_the_share_of_another(monkeypatch, fake_redis):
    monkeypatch.setattr(get_settings(), "ai_daily_budget_per_org_usd", 0.003)
    monkeypatch.setattr(get_settings(), "ai_daily_budget_usd", 1.0)
    held = reserve(MODEL, ["Hello"], 1000, "org-a")
    with pytest.raises(AIBudgetError):
        reserve(MODEL, ["Hello"], 1000, "org-a")
    reserve(MODEL, ["Hello"], 1000, "org-b")
    held.settle(_usage(10, 10))
    reserve(MODEL, ["Hello"], 1000, "org-a")  # the correction reached both counters
