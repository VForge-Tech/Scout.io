"""One JSON line per event, with what it belongs to and without secrets."""

import json
import logging
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

# A dictionary of its own for each request or job. It is changed in place, because
# what a worker thread assigns to the variable itself is not seen outside it.
_context: ContextVar[dict | None] = ContextVar("log_context", default=None)

_SECRETS = (
    # user:password@ in a URL
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@]*):[^\s/@]+@", re.I), r"\1:***@"),
    (re.compile(r"\b(bearer|basic)\s+[\w.~+/=-]{8,}", re.I), r"\1 ***"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+(\.[\w-]*)?"), "***"),  # JSON web tokens
    # Keys of this application and of the providers it calls
    (re.compile(r"\b(sk|rk|rzp|whsec|scout|ghp|github_pat|AIza|xox[abp])[_-]?[\w-]{16,}"), r"\1***"),
    (
        re.compile(
            r"""((?:password|passwd|secret|api_?key|access_token|refresh_token|token)["']?\s*[=:]\s*["']?)"""
            r"""[^\s"',&}]+""",
            re.I,
        ),
        r"\1***",
    ),
)


def redact(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


@contextmanager
def log_context(**fields: str) -> Iterator[dict]:
    """Add the fields to every line logged inside, also from threads it starts through
    ``contextvars`` (requests do)."""
    own = dict(fields)
    token = _context.set(own)
    try:
        yield own
    finally:
        _context.reset(token)


def note(**fields: str) -> None:
    """Add fields to the current context, if there is one."""
    current = _context.get()
    if current is not None:
        current.update(fields)


def current_context() -> dict:
    return dict(_context.get() or {})


class JSONLogFormatter(logging.Formatter):
    EXTRA = (
        "trace_id",
        "organization_id",
        "user_id",
        "job_id",
        "job_kind",
        "method",
        "path",
        "status",
        "duration_ms",
        "grafana_link",
    )

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            **current_context(),
        }
        for field in self.EXTRA:
            if hasattr(record, field):
                entry[field] = getattr(record, field)
        if record.exc_info and record.exc_info[0]:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, default=str)


def setup_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONLogFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.INFO)

    for logger_name in ("uvicorn", "uvicorn.access", "fastapi"):
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        logger.addHandler(handler)
        logger.propagate = False

    return root_logger
