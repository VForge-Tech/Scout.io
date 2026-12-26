import logging
from types import SimpleNamespace

import litellm
from litellm import completion as litellm_completion

from app.core.ai.budget import reserve
from app.core.ai.config import get_fallback_chain, get_model_config
from app.core.config import get_settings
from app.core.metrics import LLM_FALLBACK_TRIGGERS

logger = logging.getLogger(__name__)
settings = get_settings()

# Default timeout for LLM calls (30 seconds)
LLM_TIMEOUT = 30.0


class AIRouter:
    def __init__(self, behaviour: str = "balanced"):
        self.behaviour = behaviour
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
        stream: bool = False,
    ) -> str:
        self.last_usage = None

        # Load-test mode: deterministic canned reply, no provider call.
        if settings.mock_llm:
            return self._mock_generate(messages, max_tokens)

        fallback_models = get_fallback_chain(self.primary_model)
        # Some current models refuse any temperature but their default.
        options = {} if temperature is None else {"temperature": temperature}

        prompt = [m.get("content") or "" for m in messages]
        for model in fallback_models:
            budget = reserve(model, prompt, max_tokens or self.max_tokens)
            try:
                response = litellm_completion(
                    model=model,
                    messages=messages,
                    max_tokens=max_tokens or self.max_tokens,
                    **options,
                    stream=stream,
                    timeout=LLM_TIMEOUT,
                )
                budget.settle(getattr(response, "usage", None))
                if stream:
                    content = self._handle_stream(response)
                    if content:
                        self.last_usage = self._capture_usage(model, messages, content, response)
                        return content
                content = response.choices[0].message.content
                if content:
                    self.last_usage = self._capture_usage(model, messages, content, response)
                    return content
            except Exception as e:
                budget.failed(e)
                logger.warning("Model %s failed: %s, trying fallback", model, e)
                LLM_FALLBACK_TRIGGERS.labels(
                    primary_model=self.primary_model, fallback_model=model
                ).inc()
                continue

        return self._graceful_error_response()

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

        Fallback semantics differ slightly from ``generate()``:
        - A failure before any chunk is emitted falls through to the next model.
        - A failure *mid-stream* marks ``last_stream_error`` and stops: the
          client already saw partial tokens, so retrying a different model
          would produce duplicated/overlapping text. The caller keeps whatever
          arrived.
        """
        self.last_usage = None
        self.last_stream_error = False

        # Load-test mode: deterministic canned reply, no provider call.
        if settings.mock_llm:
            yield self._mock_generate(messages, max_tokens)
            return

        fallback_models = get_fallback_chain(self.primary_model)
        # Some current models refuse any temperature but their default.
        options = {} if temperature is None else {"temperature": temperature}

        prompt = [m.get("content") or "" for m in messages]
        for model in fallback_models:
            budget = reserve(model, prompt, max_tokens or self.max_tokens)
            try:
                response = litellm_completion(
                    model=model,
                    messages=messages,
                    max_tokens=max_tokens or self.max_tokens,
                    **options,
                    stream=True,
                    stream_options={"include_usage": True},
                    timeout=LLM_TIMEOUT,
                )
            except Exception as e:
                budget.failed(e)
                logger.warning("Model %s failed to start streaming: %s, trying fallback", model, e)
                LLM_FALLBACK_TRIGGERS.labels(
                    primary_model=self.primary_model, fallback_model=model
                ).inc()
                continue

            chunks: list[str] = []
            reported = None  # the last chunk carries the token counts
            try:
                for chunk in response:
                    reported = getattr(chunk, "usage", None) or reported
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    content = getattr(delta, "content", None) or ""
                    if content:
                        chunks.append(content)
                        yield content
            except Exception as e:
                logger.warning("Model %s stream broke mid-response: %s", model, e)
                LLM_FALLBACK_TRIGGERS.labels(
                    primary_model=self.primary_model, fallback_model=model
                ).inc()
                self.last_stream_error = True
                return

            budget.settle(reported)
            content = "".join(chunks)
            if content:
                self.last_usage = self._capture_usage(
                    model, messages, content, SimpleNamespace(usage=reported)
                )
                return

        yield self._graceful_error_response()

    def _mock_generate(self, messages: list[dict], max_tokens: int | None) -> str:
        """Deterministic canned reply for MOCK_LLM load-test mode.

        Mirrors the shapes the real provider returns (token usage captured on
        self.last_usage) so downstream billing/validation code paths still run.
        Waits MOCK_LLM_LATENCY_MS first, as a real provider would.
        """
        import time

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

    def _handle_stream(self, response) -> str:
        full_content = ""
        for chunk in response:
            delta = chunk.choices[0].delta.content or ""
            full_content += delta
        return full_content

    def _graceful_error_response(self) -> str:
        return "I'm sorry, I'm having trouble processing your request right now. Please try again later."

    def count_tokens(self, text: str) -> int:
        try:
            return litellm.token_counter(model=self.primary_model, text=text)
        except Exception:
            return len(text) // 2  # rough estimate


def get_ai_router(behaviour: str = "balanced") -> AIRouter:
    return AIRouter(behaviour=behaviour)
