"""The public demo: one organization that visitors enter without an account.

Everything a demo visitor may do is listed in ``ALLOWED``. A route that is not
listed is refused, so a new route is closed until someone decides otherwise.
"""

import re
import uuid
from uuid import UUID

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.rate_limit import client_address, hit
from app.core.security import create_access_token, decode_token
from app.models import User

DEMO_ORG_ID = UUID("6d0de300-0000-4000-8000-000000000001")
DEMO_USER_ID = UUID("6d0de300-0000-4000-8000-000000000002")
SESSION_MINUTES = 30

API = "/api/v1"
ANSWER = ("POST", f"{API}/chatbots/{{chatbot_id}}/messages/stream")
# Left out on purpose among the reads: conversations (they belong to other
# visitors), debug retrieval (it costs a model call) and the connectivity test.
ALLOWED = {
    ANSWER,
    *(
        ("GET", API + path)
        for path in (
            "/auth/me",
            "/auth/mfa/status",
            "/organizations/me",
            "/organizations/me/members",
            "/organizations/me/billing",
            "/organizations/me/analytics/summary",
            "/chatbots",
            "/chatbots/{chatbot_id}",
            "/chatbots/{chatbot_id}/policies",
            "/chatbots/{chatbot_id}/policies/{policy_id}",
            "/chatbots/{chatbot_id}/knowledge-sources",
            "/chatbots/{chatbot_id}/knowledge-sources/{source_id}",
            "/policies",
            "/knowledge-sources",
            "/analytics/organization",
            "/analytics/organization/daily",
            "/analytics/chatbot/{chatbot_id}",
            "/analytics/chatbot/{chatbot_id}/daily",
            "/analytics/source/{source_id}",
            "/analytics/sources",
            "/developer/api-keys",
            "/developer/endpoints",
            "/developer/widget-snippet",
        )
    ),
}


_ALLOWED_PATHS = [
    (method, template, re.compile(re.sub(r"\{\w+\}", "[^/]+", template)))
    for method, template in ALLOWED
]


def _operation(request: Request) -> tuple[str, str] | None:
    """The listed operation this request is, if any.

    ``route.path`` lacks the prefixes of nested routers, so the address decides
    and the route has to agree with it.
    """
    route = request.scope["route"].path
    for method, template, pattern in _ALLOWED_PATHS:
        if (
            method == request.method
            and template.endswith(route)
            and pattern.fullmatch(request.url.path)
        ):
            return method, template
    return None


def visitor_token() -> str:
    """A short session in the demo organization. The visitor id only counts messages."""
    return create_access_token(
        subject=str(DEMO_USER_ID),
        organization_id=DEMO_ORG_ID,
        extra_claims={"role": "member", "visitor": uuid.uuid4().hex},
        minutes=SESSION_MINUTES,
    )


def limit_messages(request: Request, organization_id: UUID, visitor: str) -> None:
    """Count one question to a demo chatbot. Other organizations are not affected."""
    if organization_id != DEMO_ORG_ID:
        return
    settings = get_settings()
    hit("demo-visitor", visitor, settings.demo_messages_per_visitor)
    hit("demo-address", client_address(request), settings.demo_messages_per_address)


def check_request(request: Request, user: User, bearer: str | None) -> None:
    """Refuse what a visitor of the demo may not do."""
    if user.organization_id != DEMO_ORG_ID:
        return
    operation = _operation(request)
    if operation is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The demo is read-only. This action is not available in it.",
        )
    if operation == ANSWER:
        visitor = (decode_token(bearer) or {}).get("visitor") if bearer else None
        limit_messages(request, user.organization_id, visitor or "unknown")
