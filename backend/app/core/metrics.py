"""Prometheus instrumentation for Scout.io.

Exposes:
- HTTP request rate / latency / error count per endpoint (middleware)
- Background jobs by status and broker queue depth (sampled)
- Celery task success / failure counts, in the process that ran the task
- Dependency health gauges reusing ``app.core.health.check_dependencies``
- LLM provider fallback trigger count

The ``/metrics`` endpoint is registered on the FastAPI app by ``setup_metrics``.
"""

import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Metric definitions
# ---------------------------------------------------------------------------

HTTP_REQUESTS = Counter(
    "scout_http_requests_total",
    "Total HTTP requests handled, by method / route template / status code",
    ["method", "path", "status"],
)

HTTP_REQUEST_DURATION = Histogram(
    "scout_http_request_duration_seconds",
    "HTTP request latency in seconds, by method and route template",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

CELERY_TASKS = Counter(
    "scout_celery_tasks_total",
    "Celery tasks by task name and outcome (success/failure)",
    ["task", "state"],
)

CELERY_QUEUE_DEPTH = Gauge(
    "scout_celery_queue_depth",
    "Current number of messages pending in the Celery broker queue",
    ["queue"],
)

JOBS = Gauge(
    "scout_jobs",
    "Background jobs by status; dead counts the last 24 hours",
    ["status"],
)

JOBS_OVERDUE = Gauge(
    "scout_jobs_overdue",
    "Jobs nobody has picked up two minutes after they were due",
)

DEPENDENCY_HEALTH = Gauge(
    "scout_dependency_health",
    "1 if the dependency is healthy, 0 otherwise. Labels match /health/ready services",
    ["service"],
)

LLM_FALLBACK_TRIGGERS = Counter(
    "scout_llm_fallback_triggers_total",
    "Number of times a model call failed and the router fell back to the next model",
    ["primary_model", "fallback_model"],
)

BREAKER_OPENED = Counter(
    "scout_model_breaker_opened_total",
    "Number of times a model was taken out of use for a while after repeated failures",
    ["model"],
)

ANSWERS_REFUSED = Counter(
    "scout_answers_refused_total",
    "Questions refused because too many answers were being written",
)

KEYWORD_RETRIEVALS = Counter(
    "scout_keyword_retrievals_total",
    "Number of searches that matched words because vector search was not possible",
)

RERANKER_FALLBACKS = Counter(
    "scout_reranker_fallback_triggers_total",
    "Number of times the cross-encoder reranker was unavailable and retrieval "
    "fell back to Qdrant's original similarity ranking",
)

LLM_TIME_TO_FIRST_TOKEN = Histogram(
    "scout_llm_time_to_first_token_seconds",
    "Seconds from the start of LLM generation to the first streamed token",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

LLM_TOTAL_LATENCY = Histogram(
    "scout_llm_total_latency_seconds",
    "Total seconds of LLM streaming generation, from request start to completion",
    buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0),
)

# ---------------------------------------------------------------------------
# Celery signals (task success / failure)
# ---------------------------------------------------------------------------

_celery_signals_registered = False


def _on_celery_task_success(sender=None, task_id=None, **kwargs):
    name = getattr(sender, "name", "unknown")
    CELERY_TASKS.labels(task=name, state="success").inc()


def _on_celery_task_failure(sender=None, task_id=None, **kwargs):
    name = getattr(sender, "name", "unknown")
    CELERY_TASKS.labels(task=name, state="failure").inc()


def register_celery_metrics() -> None:
    """Connect Celery signal handlers once (idempotent)."""
    global _celery_signals_registered
    if _celery_signals_registered:
        return
    from celery import signals

    signals.task_success.connect(_on_celery_task_success)
    signals.task_failure.connect(_on_celery_task_failure)
    _celery_signals_registered = True
    logger.debug("Celery metrics signals registered")


# ---------------------------------------------------------------------------
# Background sampler: queue depth + dependency health
# ---------------------------------------------------------------------------

def _sample_queue_depths() -> None:
    from kombu import Connection

    from app.celery_app import QUEUES

    url = get_settings().celery_broker_url
    if not url:
        return
    with Connection(url, connect_timeout=2) as connection:
        connection.ensure_connection(max_retries=1, timeout=3)
        for queue in QUEUES:
            channel = connection.channel()
            try:
                # Passive: asks for the size without creating the queue.
                depth = channel.queue_declare(queue=queue, passive=True).message_count
            except connection.channel_errors:
                depth = 0  # no worker or job has used it yet
            else:
                channel.close()
            CELERY_QUEUE_DEPTH.labels(queue=queue).set(depth)


def _sample_jobs() -> None:
    """Counts from the table, because nothing scrapes the workers."""
    from sqlalchemy import func

    from app.db.session import platform_session
    from app.models import BackgroundJob as Job

    now = datetime.now(timezone.utc)
    counts = dict.fromkeys(("queued", "sent", "running", "dead"), 0)
    with platform_session() as db:
        for status, count in (
            db.query(Job.status, func.count())
            .filter(Job.finished_at.is_(None))
            .group_by(Job.status)
        ):
            counts[status] = count
        counts["dead"] = (
            db.query(Job)
            .filter(Job.status == "dead", Job.finished_at > now - timedelta(days=1))
            .count()
        )
        overdue = (
            db.query(func.count()).select_from(Job)
            .filter(Job.finished_at.is_(None), Job.due_at < now - timedelta(minutes=2))
            .scalar()
        )
    for status, count in counts.items():
        JOBS.labels(status=status).set(count)
    JOBS_OVERDUE.set(overdue)


def _sample_dependency_health() -> None:
    from app.core.health import check_dependencies

    services = check_dependencies()
    for service, status in services.items():
        DEPENDENCY_HEALTH.labels(service=service).set(
            1 if status in ("ok", "skipped") else 0
        )


class _MetricsSampler(threading.Thread):
    """Periodically refresh gauges that can't be pushed synchronously."""

    def __init__(self, interval: float = 15.0):
        super().__init__(daemon=True, name="metrics-sampler")
        self.interval = interval
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.wait(self.interval):
            if get_settings().celery_enabled:
                for sample in (_sample_queue_depths, _sample_jobs):
                    try:
                        sample()
                    except Exception as e:  # noqa: BLE001
                        logger.debug("%s failed: %s", sample.__name__, type(e).__name__)
            try:
                _sample_dependency_health()
            except Exception as e:  # noqa: BLE001
                logger.debug("Dependency health sampling error: %s", e)

    def stop(self) -> None:
        self._stop_event.set()


# ---------------------------------------------------------------------------
# HTTP request metrics middleware
# ---------------------------------------------------------------------------

_SKIPPED_PATHS = {"/metrics", "/health", "/health/ready"}


def _route_template(request: Request) -> str:
    """Path with parameter values replaced by their names, for bounded labels.

    ``route.path`` alone omits the prefixes of nested routers.
    """
    if request.scope.get("route") is not None:
        names = {str(v): f"{{{k}}}" for k, v in request.scope.get("path_params", {}).items()}
        return "/".join(names.get(part, part) for part in request.url.path.split("/"))
    # Fall back to the first two path segments to bound cardinality for 404s.
    segments = request.url.path.strip("/").split("/")
    return "/" + "/".join(segments[:2]) if segments[0] else "/"


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path in _SKIPPED_PATHS:
            return await call_next(request)

        # The route is known only after routing, so the label is read afterwards.
        method = request.method
        start = time.perf_counter()
        try:
            response: Response = await call_next(request)
        except Exception:
            path = _route_template(request)
            HTTP_REQUESTS.labels(method=method, path=path, status="500").inc()
            HTTP_REQUEST_DURATION.labels(method=method, path=path).observe(
                time.perf_counter() - start
            )
            raise
        path = _route_template(request)
        HTTP_REQUESTS.labels(method=method, path=path, status=str(response.status_code)).inc()
        HTTP_REQUEST_DURATION.labels(method=method, path=path).observe(
            time.perf_counter() - start
        )
        self._log_request(request, method, path, response.status_code, start)
        return response

    @staticmethod
    def _log_request(request, method: str, path: str, status_code: int, start: float) -> None:
        trace_id = getattr(request.state, "trace_id", None) or str(uuid.uuid4())
        request_logger = logging.getLogger("scout.request")
        request_logger.info(
            "request_completed",
            extra={
                "trace_id": trace_id,
                "method": method,
                "path": path,
                "status": status_code,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                "grafana_link": grafana_log_link(trace_id),
            },
        )


# ---------------------------------------------------------------------------
# App wiring
# ---------------------------------------------------------------------------

_sampler: Optional[_MetricsSampler] = None


def setup_metrics(app) -> None:
    """Add the /metrics route and the request middleware."""
    from fastapi import FastAPI
    from fastapi.responses import Response as FastAPIResponse

    async def metrics_endpoint() -> Response:
        return FastAPIResponse(
            content=generate_latest(),
            media_type=CONTENT_TYPE_LATEST,
        )

    if get_settings().expose_metrics:
        app.get("/metrics", include_in_schema=False)(metrics_endpoint)

    app.add_middleware(MetricsMiddleware)
    register_celery_metrics()


def start_sampler() -> None:
    global _sampler
    if _sampler is None:
        _sampler = _MetricsSampler()
        _sampler.start()


def stop_sampler() -> None:
    global _sampler
    if _sampler is not None:
        _sampler.stop()
        _sampler = None


def trace_id_for_request(request: Request) -> str:
    """Return the request trace_id (set by TracingMiddleware)."""
    return getattr(request.state, "trace_id", None) or str(uuid.uuid4())


def grafana_log_link(trace_id: str, base_url: str = None) -> str:
    """Build a Grafana Explore (Loki) deep-link for a given trace_id.

    The link pattern lets an on-call engineer jump from an alert straight to the
    JSON logs carrying that trace_id. Override the base URL via
    GRAFANA_BASE_URL (default http://grafana:3000).
    """
    from urllib.parse import quote

    base = base_url or get_settings().grafana_base_url or "http://grafana:3000"
    pane = {
        "datasource": "scout-loki",
        "queries": [{"refId": "A", "expr": f'{{service=~".+"}} |= `{trace_id}`'}],
        "range": {"from": "now-6h", "to": "now"},
    }
    panes = quote(json.dumps({"log": pane}, separators=(",", ":")))
    return f"{base}/explore?schemaVersion=1&orgId=1&panes={panes}"
