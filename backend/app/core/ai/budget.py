"""A daily ceiling on what model providers may cost, shared through Redis.

The price of the largest possible answer is reserved before a call and corrected
after it, so calls running at the same time cannot pass the ceiling together.
Without Redis nothing can be counted, and calls are refused.
"""

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import litellm
import redis

from app.core.config import get_settings
from app.core.redis_pool import get_redis_client

logger = logging.getLogger(__name__)

# Dollars per token when the bundled price list does not know the model. On the
# high side, so that an unknown model cannot be cheaper here than on the bill.
UNKNOWN_PRICE = (10e-6, 50e-6)
_KEEP_SECONDS = 2 * 86400


class AIBudgetError(Exception):
    """No model call may be made now. The message is safe to show."""

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


def _price(model: str) -> tuple[float, float]:
    known = litellm.model_cost.get(model) or {}
    prompt, completion = known.get("input_cost_per_token"), known.get("output_cost_per_token")
    if prompt is None:
        return UNKNOWN_PRICE
    return prompt, completion or 0.0


def _micros(model: str, prompt_tokens: int, completion_tokens: int) -> int:
    """Cost in millionths of a dollar, rounded up so that no call is free."""
    prompt, completion = _price(model)
    return max(1, math.ceil((prompt_tokens * prompt + completion_tokens * completion) * 1e6))


def _seconds_to_midnight(now: datetime) -> int:
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((tomorrow - now).total_seconds()) + 1


@dataclass
class Reservation:
    model: str
    key: str
    micros: int

    def _give_back(self, micros: int) -> None:
        try:
            get_redis_client().decrby(self.key, micros)
        except redis.RedisError as exc:
            logger.warning("Budget not corrected, so it counts too much: %s", type(exc).__name__)

    def settle(self, usage) -> None:
        """Replace the estimate by what the provider reports. No report, no change."""
        prompt = getattr(usage, "prompt_tokens", None)
        completion = getattr(usage, "completion_tokens", None) or 0
        if isinstance(prompt, int) and prompt > 0 and isinstance(completion, int):
            self._give_back(self.micros - _micros(self.model, prompt, completion))

    def failed(self, exc: Exception) -> None:
        """A request the provider refused costs nothing. After a timeout it may have."""
        status = getattr(exc, "status_code", None)
        if isinstance(status, int) and 400 <= status < 500 and status != 408:
            self._give_back(self.micros)


class _Unlimited:
    def settle(self, usage) -> None: ...

    def failed(self, exc: Exception) -> None: ...


def reserve(model: str, texts: list[str], max_tokens: int = 0) -> Reservation | _Unlimited:
    """Set money aside for one call, or raise ``AIBudgetError``."""
    settings = get_settings()
    if settings.ai_daily_budget_usd is None:
        return _Unlimited()
    now = datetime.now(timezone.utc)
    key = f"ai-spend:{now:%Y-%m-%d}"
    # Two bytes a token is more than providers count for any common language.
    prompt_tokens = sum(len(t.encode()) // 2 + 10 for t in texts)
    micros = _micros(model, prompt_tokens, max_tokens)
    try:
        if not settings.redis_url:
            raise redis.ConnectionError("REDIS_URL is not set")
        client = get_redis_client()
        with client.pipeline(transaction=True) as pipe:
            pipe.set(key, 0, ex=_KEEP_SECONDS, nx=True)
            pipe.incrby(key, micros)
            _, total = pipe.execute()
        if total <= settings.ai_daily_budget_usd * 1e6:
            return Reservation(model, key, micros)
        client.decrby(key, micros)
    except redis.RedisError as exc:
        logger.error("Model calls are refused: the budget cannot be read (%s)", type(exc).__name__)
        raise AIBudgetError(
            "AI answers are paused because the spending limit cannot be checked. "
            "Try again in a few minutes.",
            retry_after=60,
        ) from exc
    raise AIBudgetError(
        "Today's budget for AI answers is used up. It resets at 00:00 UTC.",
        retry_after=_seconds_to_midnight(now),
    )
