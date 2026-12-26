"""Error reports and traces, each sent only when its address is configured.

``SENTRY_DSN`` turns on error reports (Sentry, or GlitchTip with the same protocol).
``OTEL_EXPORTER_OTLP_ENDPOINT`` turns on traces. What customers write does not leave
with either: no request bodies, no local variables, no values of SQL statements.
"""

import logging
import os

from app.core.config import get_settings
from app.core.logging_config import current_context, redact

logger = logging.getLogger(__name__)

_LONGEST = 300


def _shorten(value: str) -> str:
    """Errors of providers and parsers may quote the text they failed on."""
    return redact(value.splitlines()[0] if value else "")[:_LONGEST]


def clean_event(event: dict, hint: dict) -> dict:
    """What is left of an error report before it is sent."""
    for name in ("breadcrumbs", "user", "extra"):
        event.pop(name, None)
    request = event.get("request")
    if request:
        # The path stays; headers, cookies, query and body do not.
        event["request"] = {
            "method": request.get("method"),
            "url": (request.get("url") or "").split("?")[0],
        }
    for error in (event.get("exception") or {}).get("values") or []:
        error["value"] = _shorten(error.get("value") or "")
    entry = event.get("logentry")
    if entry:
        # The template without its values; the full line is in the log.
        event["logentry"] = {"message": _shorten(entry.get("message") or "")}
    if event.get("message"):
        event["message"] = _shorten(event["message"])
    failed = (hint.get("exc_info") or (None, None, None))[1]
    context = getattr(failed, "log_context", None) or current_context()
    event["tags"] = {**(event.get("tags") or {}), **context}
    return event


def setup_error_reports(**overrides) -> bool:
    settings = get_settings()
    if not settings.sentry_dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=os.getenv("DEPLOYMENT_ENV", "development"),
        release=settings.release or None,
        before_send=clean_event,
        send_default_pii=False,
        include_local_variables=False,
        include_source_context=False,
        max_request_body_size="never",
        max_breadcrumbs=0,
        # Not every library found: some of those send prompts.
        auto_enabling_integrations=False,
        integrations=[StarletteIntegration(), FastApiIntegration(), CeleryIntegration()],
        **overrides,
    )
    return True


def current_trace_id() -> str | None:
    from opentelemetry import trace

    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def setup_traces(service: str, app=None, exporter=None) -> bool:
    """Record requests, SQL statements, Redis commands, HTTP calls and jobs."""
    if exporter is None and not get_settings().otel_exporter_otlp_endpoint:
        return False
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.celery import CeleryInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.redis import RedisInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    from app.db.session import engine

    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": service,
                "service.version": get_settings().release or "unknown",
                "deployment.environment.name": os.getenv("DEPLOYMENT_ENV", "development"),
            }
        )
    )
    # Address, headers and sampling come from the standard OTEL_ variables.
    provider.add_span_processor(BatchSpanProcessor(exporter or OTLPSpanExporter()))
    trace.set_tracer_provider(provider)

    SQLAlchemyInstrumentor().instrument(engine=engine)
    RedisInstrumentor().instrument()
    HTTPXClientInstrumentor().instrument()
    if app is None:
        CeleryInstrumentor().instrument()
    else:
        FastAPIInstrumentor.instrument_app(app, excluded_urls="/health,/metrics")
    return True
