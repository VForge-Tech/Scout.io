"""The id that ties the log lines, the trace and the answer of one request together."""

import re
from uuid import uuid4

from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders

from app.core.logging_config import log_context
from app.core.telemetry import current_trace_id

HEADER = "X-Trace-ID"
_ACCEPTED = re.compile(r"[A-Za-z0-9-]{8,64}")


class TracingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = Headers(scope=scope).get(HEADER, "")
        # The caller's id is written to the log, so it has to look like one.
        trace_id = current_trace_id() or (
            given if _ACCEPTED.fullmatch(given) else uuid4().hex
        )
        scope.setdefault("state", {})["trace_id"] = trace_id

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[HEADER] = trace_id
            await send(message)

        with log_context(trace_id=trace_id) as context:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception as exc:
                # Reported further out, where this context has ended.
                exc.log_context = dict(context)
                raise


def setup_tracing(app: FastAPI) -> None:
    app.add_middleware(TracingMiddleware)
