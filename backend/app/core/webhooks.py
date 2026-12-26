"""Events sent to addresses an organization registered.

Signed the way https://www.standardwebhooks.com describes, so receivers can use an
existing library. See docs/integrations/webhooks.md.
"""

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core import jobs
from app.core.config import get_settings
from app.models import Webhook

EVENTS = ("sync.completed", "sync.failed")
DELIVER = "webhook.deliver"
_PREFIX = "whsec_"


def new_secret() -> str:
    return _PREFIX + base64.b64encode(secrets.token_bytes(32)).decode()


def emit(db: Session, organization_id: UUID, event_type: str, data: dict) -> None:
    """Queue the event for every address that wants it, in the caller's transaction."""
    if not get_settings().celery_enabled:
        return  # nobody would deliver it
    event = {
        "id": f"evt_{uuid4().hex}",
        "type": event_type,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data": data,
    }
    webhooks = db.query(Webhook).filter(
        Webhook.organization_id == organization_id,
        Webhook.is_active.is_(True),
        Webhook.secret.isnot(None),
    )
    for webhook in webhooks:
        if event_type in webhook.events.split(","):
            jobs.enqueue(
                db, DELIVER, event, organization_id=organization_id, subject_id=webhook.id
            )


def request_body(event: dict) -> bytes:
    """The same bytes at every attempt, whatever order the database keeps keys in."""
    return json.dumps(event, sort_keys=True, separators=(",", ":")).encode()


def signed_headers(secret: str, event_id: str, body: bytes, timestamp: int) -> dict[str, str]:
    key = base64.b64decode(secret.removeprefix(_PREFIX))
    digest = hmac.new(key, f"{event_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return {
        "Content-Type": "application/json",
        "webhook-id": event_id,
        "webhook-timestamp": str(timestamp),
        "webhook-signature": f"v1,{base64.b64encode(digest).decode()}",
    }
