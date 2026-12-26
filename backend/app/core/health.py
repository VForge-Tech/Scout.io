"""Dependency health checks shared by /health/ready and the metrics sampler.

Centralises the Postgres / Redis / Qdrant connectivity checks so the readiness
endpoint and the Prometheus dependency-health gauge stay in sync.
"""

import logging

logger = logging.getLogger(__name__)

# Without these the API cannot serve anything. The others degrade it.
REQUIRED = ("database",)


def _failed(service: str, exc: Exception) -> str:
    """Log the cause; driver messages can contain hosts and credentials."""
    logger.warning("Dependency check failed for %s: %s", service, type(exc).__name__)
    return f"error: {type(exc).__name__}"


def readiness() -> tuple[int, dict]:
    """HTTP status and body for /health/ready."""
    services = check_dependencies()
    ready = all(services.get(name) == "ok" for name in REQUIRED)
    healthy = all(v in ("ok", "skipped") for v in services.values())
    status = "healthy" if healthy else "degraded" if ready else "unavailable"
    return (200 if ready else 503), {"status": status, "services": services}


def check_dependencies() -> dict[str, str]:
    """Return {service: status} where status is "ok" or an error string."""
    from app.core.config import get_settings
    from app.db.session import SessionLocal

    settings = get_settings()
    services: dict[str, str] = {"self": "ok"}

    try:
        from sqlalchemy import text

        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        services["database"] = "ok"
    except Exception as e:  # noqa: BLE001
        services["database"] = _failed("database", e)

    if not settings.redis_url:
        services["redis"] = "skipped"
    else:
        try:
            import redis

            r = redis.from_url(settings.redis_url, socket_connect_timeout=2)
            r.ping()
            r.close()
            services["redis"] = "ok"
        except Exception as e:  # noqa: BLE001
            services["redis"] = _failed("redis", e)

    if not settings.qdrant_enabled or not settings.qdrant_url:
        services["qdrant"] = "skipped"
    else:
        try:
            from qdrant_client import QdrantClient

            qdrant = QdrantClient(
                url=settings.qdrant_url,
                api_key=getattr(settings, "qdrant_api_key", None),
                timeout=5,
            )
            qdrant.get_collections()
            services["qdrant"] = "ok"
        except Exception as e:  # noqa: BLE001
            services["qdrant"] = _failed("qdrant", e)

    return services


def dependencies_healthy() -> bool:
    """True when every required dependency reports ok.

    Services skipped because their feature is disabled (e.g. Qdrant when
    ``qdrant_enabled=false``) are not considered failures.
    """
    return all(v in ("ok", "skipped") for v in check_dependencies().values())
