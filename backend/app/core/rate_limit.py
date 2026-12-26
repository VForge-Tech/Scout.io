"""Request limits counted in Redis, so every process shares them.

When Redis cannot be reached the count continues in this process for a while:
the limit gets looser, but it neither disappears nor takes the API down.
"""

import logging
import threading
import time
from collections.abc import Callable

import redis
from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.redis_pool import get_redis_client

logger = logging.getLogger(__name__)

_PERIODS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
_REDIS_RETRY_SECONDS = 30

_lock = threading.Lock()
_local: dict[str, tuple[int, float]] = {}  # key -> (count, time it ends)
_redis_down_until = 0.0


def parse_limit(value: str) -> tuple[int, int]:
    """``"10/minute"`` or ``"10/15 minute"`` as (count, seconds)."""
    count, _, period = value.partition("/")
    amount, _, unit = period.strip().rpartition(" ")
    return int(count), int(amount or 1) * _PERIODS[unit.rstrip("s")]


def client_address(request: Request) -> str:
    """The caller's address, as reported by the proxies we were told to trust.

    Each proxy appends the address it saw to X-Forwarded-For, so with N trusted
    proxies the Nth entry from the right is the caller. Anything further left was
    sent by the caller and can be invented.
    """
    direct = request.client.host if request.client else "unknown"
    trusted = get_settings().trusted_proxy_count
    if trusted <= 0:
        return direct
    chain = [part.strip() for part in request.headers.get("X-Forwarded-For", "").split(",")]
    return chain[-trusted] if len(chain) >= trusted and chain[-trusted] else direct


def _with_redis(operation: Callable[[redis.Redis], tuple[int, int]]) -> tuple[int, int] | None:
    global _redis_down_until
    if not get_settings().redis_url or time.monotonic() < _redis_down_until:
        return None
    try:
        return operation(get_redis_client())
    except redis.RedisError as exc:
        _redis_down_until = time.monotonic() + _REDIS_RETRY_SECONDS
        logger.warning("Rate limits are counted per process: %s", type(exc).__name__)
        return None


def _add(key: str, amount: int, window: int) -> tuple[int, int]:
    """Add to a counter; returns its value and the seconds until it resets."""

    def in_redis(client: redis.Redis) -> tuple[int, int]:
        with client.pipeline(transaction=True) as pipe:
            pipe.set(key, 0, ex=window, nx=True)
            pipe.incrby(key, amount)
            pipe.ttl(key)
            _, count, ttl = pipe.execute()
        return int(count), max(int(ttl), 1)

    shared = _with_redis(in_redis)
    if shared is not None:
        return shared
    now = time.monotonic()
    with _lock:
        if len(_local) > 10_000:
            for old in [k for k, (_, ends) in _local.items() if ends <= now]:
                del _local[old]
        count, ends = _local.get(key, (0, 0.0))
        if ends <= now:
            count, ends = 0, now + window
        _local[key] = (count + amount, ends)
        return count + amount, max(int(ends - now), 1)


def _refuse(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many requests. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


def hit(scope: str, who: str, limit: str) -> None:
    """Count one request and refuse it with 429 when it is over the limit."""
    allowed, window = parse_limit(limit)
    count, retry_after = _add(f"limit:{scope}:{who}", 1, window)
    if count > allowed:
        raise _refuse(retry_after)


class Attempts:
    """Counts failed attempts; correct ones are free and clear the count."""

    def __init__(self, scope: str, who: str, limit: str):
        self.key = f"limit:{scope}:{who}"
        self.allowed, self.window = parse_limit(limit)

    def check(self) -> None:
        count, retry_after = _add(self.key, 0, self.window)
        if count >= self.allowed:
            raise _refuse(retry_after)

    def failed(self) -> None:
        _add(self.key, 1, self.window)

    def clear(self) -> None:
        def in_redis(client: redis.Redis) -> tuple[int, int]:
            client.delete(self.key)
            return 0, 0

        _with_redis(in_redis)
        with _lock:
            _local.pop(self.key, None)


def limit_address(scope: str, setting: str) -> Callable[[Request], None]:
    """Dependency: limit a route per caller address by the named setting."""

    def dependency(request: Request) -> None:
        hit(scope, client_address(request), getattr(get_settings(), setting))

    return dependency
