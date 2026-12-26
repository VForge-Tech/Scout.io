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

from app.core.ai.errors import AIBudgetError
from app.core.config import get_settings
from app.core.redis_pool import get_redis_client

logger = logging.getLogger(__name__)

# Dollars per token when the bundled price list does not know the model. On the
# high side, so that an unknown model cannot be cheaper here than on the bill.
UNKNOWN_PRICE = (10e-6, 50e-6)
_KEEP_SECONDS = 2 * 86400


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
    keys: list[str]
    micros: int

    def _give_back(self, micros: int) -> None:
        try:
            client = get_redis_client()
            for key in self.keys:
                client.decrby(key, micros)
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


def reserve(
    model: str, texts: list[str], max_tokens: int = 0, organization_id: str | None = None
) -> Reservation | _Unlimited:
    """Set money aside for one call, or raise ``AIBudgetError``."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    limits: dict[str, float] = {}
    if settings.ai_daily_budget_usd is not None:
        limits[f"ai-spend:{now:%Y-%m-%d}"] = settings.ai_daily_budget_usd
    if settings.ai_daily_budget_per_org_usd is not None and organization_id:
        limits[f"ai-spend:{now:%Y-%m-%d}:{organization_id}"] = settings.ai_daily_budget_per_org_usd
    if not limits:
        return _Unlimited()
    # Two bytes a token is more than providers count for any common language.
    prompt_tokens = sum(len(t.encode()) // 2 + 10 for t in texts)
    held = Reservation(model, list(limits), _micros(model, prompt_tokens, max_tokens))
    try:
        if not settings.redis_url:
            raise redis.ConnectionError("REDIS_URL is not set")
        with get_redis_client().pipeline(transaction=True) as pipe:
            for key in limits:
                pipe.set(key, 0, ex=_KEEP_SECONDS, nx=True)
                pipe.incrby(key, held.micros)
            totals = pipe.execute()[1::2]
    except redis.RedisError as exc:
        logger.error("Model calls are refused: the budget cannot be read (%s)", type(exc).__name__)
        raise AIBudgetError(
            "AI answers are paused because the spending limit cannot be checked. "
            "Try again in a few minutes.",
            retry_after=60,
        ) from exc
    if all(total <= limit * 1e6 for total, limit in zip(totals, limits.values(), strict=True)):
        return held
    held._give_back(held.micros)
    raise AIBudgetError(
        "Today's budget for AI answers is used up. It resets at 00:00 UTC.",
        retry_after=_seconds_to_midnight(now),
    )
