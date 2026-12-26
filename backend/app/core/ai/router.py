import logging
import time
from types import SimpleNamespace

import litellm
from litellm import completion as litellm_completion

from app.core.ai.breaker import Breaker
from app.core.ai.budget import reserve
from app.core.ai.config import get_fallback_chain, get_model_config
from app.core.ai.errors import AIUnavailableError
from app.core.config import get_settings
from app.core.metrics import LLM_FALLBACK_TRIGGERS

logger = logging.getLogger(__name__)
settings = get_settings()



class AIRouter:
    def __init__(self, behaviour: str = "balanced", organization_id: str | None = None):
        self.behaviour = behaviour
        self.organization_id = organization_id  # whose budget pays
        # time.monotonic() after which no more is attempted. Set by the pipeline
        # for a whole answer; otherwise each call gets the full time.
        self.deadline: float | None = None
        model_config = get_model_config(behaviour)
        self.primary_model = model_config.model
        self.max_tokens = model_config.max_tokens
        # Captured from the last successful completion: model actually used,
        # plus token counts (used by ResponsePipeline to record LLMUsage).
        self.last_usage: dict | None = None
        # Set by generate_stream() when a provider stream breaks mid-response
        # (the client already received partial tokens, so no fallback retry).
        self.last_stream_error: bool = False

    def generate(
        self,
        messages: list[dict],
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        """The whole answer, or ``AIUnavailableError`` when no model gives one."""
        self.last_usage = None

        # Load-test mode: deterministic canned reply, no provider call.
        if settings.mock_llm:
            return self._mock_generate(messages, max_tokens)

        for model, breaker, budget, options in self._attempts(messages, max_tokens, temperature):
            try:
                response = litellm_completion(model=model, messages=messages, **options)
                content = response.choices[0].message.content
            except Exception as exc:
                self._failed(model, breaker, budget, exc)
                continue
            breaker.succeeded()
            budget.settle(getattr(response, "usage", None))
            if content:
                self.last_usage = self._capture_usage(model, messages, content, response)
                return content
        raise AIUnavailableError

    def generate_stream(
        self,
        messages: list[dict],
        max_tokens: int | None = None,
        temperature: float | None = None,
    ):
        """Generator that yields response text chunks as they arrive.

        Same fallback chain as ``generate()``, but exposes token deltas to the
        caller so they can be streamed to the client (SSE). ``last_usage`` is
        populated with the full accumulated content once the stream completes.

        - A failure before any text falls through to the next model.
        - A failure *mid-stream*, or the deadline, marks ``last_stream_error``
          and stops: the client already saw partial tokens, so retrying a
          different model would produce duplicated text. The caller keeps
          whatever arrived.
        """
        self.last_usage = None
        self.last_stream_error = False

        # Load-test mode: deterministic canned reply, no provider call.
        if settings.mock_llm:
            yield self._mock_generate(messages, max_tokens)
            return

        for model, breaker, budget, options in self._attempts(messages, max_tokens, temperature):
            chunks: list[str] = []
            reported = None  # the last chunk carries the token counts
            try:
                response = litellm_completion(
                    model=model,
                    messages=messages,
                    stream=True,
                    stream_options={"include_usage": True},
                    **options,
                )
                for chunk in response:
                    if time.monotonic() > self._ends:
                        raise TimeoutError("the answer took too long")
                    reported = getattr(chunk, "usage", None) or reported
                    choices = getattr(chunk, "choices", None) or []
                    delta = getattr(choices[0], "delta", None) if choices else None
                    content = getattr(delta, "content", None) or ""
                    if content:
                        chunks.append(content)
                        yield content
            except Exception as exc:
                self._failed(model, breaker, budget, exc)
                if chunks:
                    self.last_stream_error = True
                    return
                continue

            breaker.succeeded()
            budget.settle(reported)
            content = "".join(chunks)
            if content:
                self.last_usage = self._capture_usage(
                    model, messages, content, SimpleNamespace(usage=reported)
                )
                return
        raise AIUnavailableError

    def _attempts(self, messages: list[dict], max_tokens: int | None, temperature: float | None):
        """The models worth trying now, each with its breaker, budget and options."""
        self._ends = self.deadline or time.monotonic() + settings.answer_deadline_seconds
        max_tokens = max_tokens or self.max_tokens
        prompt = [m.get("content") or "" for m in messages]
        for model in get_fallback_chain(self.primary_model):
            left = self._ends - time.monotonic()
            if left < 1:
                logger.warning("No time left to try %s", model)
                return
            breaker = Breaker(model)
            if not breaker.allows():
                continue
            budget = reserve(model, prompt, max_tokens, self.organization_id)
            options = {
                "max_tokens": max_tokens,
                "timeout": min(settings.llm_timeout_seconds, left),
                # The client would repeat a failed call twice, each with the full
                # timeout. The next model is the retry.
                "max_retries": 0,
            }
            # Some current models refuse any temperature but their default.
            if temperature is not None:
                options["temperature"] = temperature
            yield model, breaker, budget, options

    def _failed(self, model: str, breaker: Breaker, budget, exc: Exception) -> None:
        breaker.failed(exc)
        budget.failed(exc)
        logger.warning("Model %s failed (%s): %s", model, type(exc).__name__, exc)
        LLM_FALLBACK_TRIGGERS.labels(primary_model=self.primary_model, fallback_model=model).inc()

    def _mock_generate(self, messages: list[dict], max_tokens: int | None) -> str:
        """Deterministic canned reply for MOCK_LLM load-test mode.

        Mirrors the shapes the real provider returns (token usage captured on
        self.last_usage) so downstream billing/validation code paths still run.
        Waits MOCK_LLM_LATENCY_MS first, as a real provider would.
        """
        time.sleep(settings.mock_llm_latency_ms / 1000)
        user_content = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
            "",
        )
        reply = f"[mock] Load-test reply for: {user_content[:120]}"
        prompt_text = "".join(m.get("content") or "" for m in messages)
        self.last_usage = {
            "model": self.primary_model,
            "prompt_tokens": self.count_tokens(prompt_text),
            "completion_tokens": self.count_tokens(reply),
            "total_tokens": self.count_tokens(prompt_text) + self.count_tokens(reply),
        }
        return reply

    def _capture_usage(
        self, model: str, messages: list[dict], content: str, response=None
    ) -> dict:
        """Build a usage dict, preferring the provider-reported token counts."""
        prompt_tokens = completion_tokens = total_tokens = None
        usage = getattr(response, "usage", None) if response is not None else None
        if usage is not None:
            prompt_tokens = getattr(usage, "prompt_tokens", None)
            completion_tokens = getattr(usage, "completion_tokens", None)
            total_tokens = getattr(usage, "total_tokens", None)
        if prompt_tokens is None or completion_tokens is None:
            prompt_text = "".join(m.get("content") or "" for m in messages)
            prompt_tokens = self.count_tokens(prompt_text)
            completion_tokens = self.count_tokens(content)
        if total_tokens is None:
            total_tokens = prompt_tokens + completion_tokens
        return {
            "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        }

    def count_tokens(self, text: str) -> int:
        try:
            return litellm.token_counter(model=self.primary_model, text=text)
        except Exception:
            return len(text) // 2  # rough estimate


def get_ai_router(behaviour: str = "balanced") -> AIRouter:
    return AIRouter(behaviour=behaviour)
