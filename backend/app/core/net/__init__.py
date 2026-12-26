"""Outbound requests to addresses a tenant supplied. See docs/decisions/0007."""

from app.core.net.address import OutboundError, resolve_public
from app.core.net.http import fetch

__all__ = ["OutboundError", "fetch", "resolve_public"]
