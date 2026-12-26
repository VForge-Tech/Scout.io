"""Stops calling a model that keeps failing, and tries it again now and then.

The state is in Redis, so all processes learn from one another. Without Redis
every call is allowed; the deadline for the whole answer still holds.

closed: calls pass. FAILURES in a row, with no success in between, open it.
open: calls are refused for OPEN_SECONDS.
half open: one caller at a time may try. Success closes it, failure opens it.
"""

import logging

from app.core.config import get_settings
from app.core.metrics import BREAKER_OPENED
from app.core.redis_pool import with_redis

logger = logging.getLogger(__name__)

FAILURES = 5
WINDOW_SECONDS = 60  # failures further apart than this do not add up
OPEN_SECONDS = 30
TRIPPED_SECONDS = 600  # after this long without any call, start afresh


def is_outage(exc: Exception) -> bool:
    """Whether a failure says something about the provider, not about the request.

    A wrong key or a retired model (401, 403, 404) counts: every call will fail.
    """
    status = getattr(exc, "status_code", None)
    return not isinstance(status, int) or status in (401, 403, 404, 408, 429) or status >= 500


class Breaker:
    def __init__(self, model: str):
        self.model = model
        base = f"breaker:{model}"
        self._failures, self._open = f"{base}:failures", f"{base}:open"
        self._tripped, self._probe = f"{base}:tripped", f"{base}:probe"

    def allows(self) -> bool:
        def ask(client):
            is_open, tripped = client.mget(self._open, self._tripped)
            if is_open:
                return False
            if tripped:
                seconds = int(get_settings().llm_timeout_seconds) + 5
                return bool(client.set(self._probe, 1, nx=True, ex=seconds))
            return True

        return with_redis(ask, default=True)

    def succeeded(self) -> None:
        with_redis(
            lambda c: c.delete(self._failures, self._open, self._tripped, self._probe), default=None
        )

    def failed(self, exc: Exception) -> None:
        if not is_outage(exc):
            # The provider answered, so a probe has done its job.
            return self.succeeded()

        def count(client):
            failures = client.incr(self._failures)
            client.expire(self._failures, WINDOW_SECONDS)
            if failures < FAILURES and not client.exists(self._tripped):
                return False
            client.set(self._open, 1, ex=OPEN_SECONDS)
            client.set(self._tripped, 1, ex=TRIPPED_SECONDS)
            client.delete(self._failures, self._probe)
            return True

        if with_redis(count, default=False):
            BREAKER_OPENED.labels(model=self.model).inc()
            logger.error("Model %s is skipped for %d s: %s", self.model, OPEN_SECONDS, type(exc).__name__)
