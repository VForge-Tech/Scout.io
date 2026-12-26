"""Shared Redis connection pool for the application."""

import logging
import time
from collections.abc import Callable

import redis
from typing import Optional

from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)


class RedisPool:
    """Singleton Redis connection pool."""

    _pool: Optional[redis.ConnectionPool] = None
    _client: Optional[redis.Redis] = None

    @classmethod
    def get_pool(cls) -> redis.ConnectionPool:
        """Get or create the connection pool singleton."""
        if cls._pool is None:
            cls._pool = redis.ConnectionPool.from_url(
                settings.redis_url,
                max_connections=20,
                socket_timeout=5.0,
                socket_connect_timeout=5.0,
                socket_keepalive=True,
                health_check_interval=30,
                decode_responses=False,
            )
        return cls._pool

    @classmethod
    def get_client(cls) -> redis.Redis:
        """Get a Redis client from the pool."""
        if cls._client is None:
            cls._client = redis.Redis(connection_pool=cls.get_pool())
        return cls._client

    @classmethod
    def close(cls):
        """Close the pool and client."""
        if cls._client:
            cls._client.close()
            cls._client = None
        if cls._pool:
            cls._pool.disconnect()
            cls._pool = None


def get_redis_client() -> redis.Redis:
    """Get a Redis client from the shared pool."""
    return RedisPool.get_client()


def get_redis_pool() -> redis.ConnectionPool:
    """Get the shared Redis connection pool."""
    return RedisPool.get_pool()


# After a failure Redis is left alone for a moment, so that a request with ten
# optional lookups does not wait ten times for the same unreachable server.
PAUSE_SECONDS = 5.0
_paused_until = 0.0


def with_redis[T](action: Callable[[redis.Redis], T], default: T, client: redis.Redis | None = None) -> T:
    """Run an action the caller can do without. Not for limits that must hold."""
    global _paused_until
    if not settings.redis_url or time.monotonic() < _paused_until:
        return default
    try:
        return action(client or get_redis_client())
    except redis.RedisError as exc:
        _paused_until = time.monotonic() + PAUSE_SECONDS
        logger.warning("Going on without Redis: %s", type(exc).__name__)
        return default
