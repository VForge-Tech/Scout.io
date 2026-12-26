"""API keys: creation and lookup. See docs/decisions/0005-api-key-hashing.md."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from sqlalchemy.orm import Session

from app.db.session import bind_organization, bind_platform
from app.models import ApiKey, User

API_KEY_PREFIX = "sco_"
PREFIX_LENGTH = 8
KEY_LENGTH = len(API_KEY_PREFIX) + 64
LAST_USED_RESOLUTION = timedelta(minutes=1)


def generate_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_hex(32)


def hash_api_key(key: str) -> str:
    # The key is 256 random bits, so a fast hash is enough and can be indexed.
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)  # SQLite


def _find(db: Session, key: str) -> ApiKey | None:
    digest = hash_api_key(key)
    row = db.query(ApiKey).filter(ApiKey.key_sha256 == digest).first()
    if row is not None:
        return row
    # Keys made before the indexed hash existed: check the few with the same
    # prefix once, then store the new hash.
    old = db.query(ApiKey).filter(
        ApiKey.key_sha256.is_(None),
        ApiKey.key_prefix == key[:PREFIX_LENGTH],
        ApiKey.is_active.is_(True),
    )
    for row in old:
        if row.key_hash and bcrypt.checkpw(key.encode("utf-8"), row.key_hash.encode("utf-8")):
            row.key_sha256 = digest
            return row
    return None


def authenticate_api_key(key: str, db: Session) -> User | None:
    """The user a valid key acts as, with ``db`` bound to the key's organization."""
    if len(key) != KEY_LENGTH or not key.startswith(API_KEY_PREFIX) or not key.isascii():
        return None
    bind_platform(db)  # the organization is not known until the key is found
    row = _find(db, key)
    now = datetime.now(timezone.utc)
    if row is None or not row.is_active or _aware(row.expires_at) <= now:
        return None
    user = db.get(User, row.user_id)
    if (
        user is None
        or not user.is_active
        or row.organization_id is None
        or user.organization_id != row.organization_id
    ):
        return None
    organization_id = row.organization_id
    if row.last_used_at is None or now - _aware(row.last_used_at) > LAST_USED_RESOLUTION:
        row.last_used_at = now
    if db.is_modified(row):
        db.commit()
    bind_organization(db, organization_id)
    return user
