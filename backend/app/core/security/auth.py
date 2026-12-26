from datetime import datetime, timedelta, timezone
from uuid import UUID

import bcrypt
import jwt

from app.core.config import get_settings

settings = get_settings()


def _bcrypt_input(password: str) -> bytes:
    # bcrypt reads 72 bytes. Version 5 raises on longer input instead of
    # ignoring the rest, so keep the earlier behaviour for existing hashes.
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_bcrypt_input(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(_bcrypt_input(plain), hashed.encode("utf-8"))


def create_access_token(
    subject: str,
    organization_id: UUID | str | None = None,
    extra_claims: dict | None = None,
    minutes: int | None = None,
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=minutes or settings.jwt_expiration_minutes
    )
    payload = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "access",
    }
    if organization_id is not None:
        payload["org_id"] = str(organization_id)
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def create_refresh_token(
    subject: str, organization_id: UUID | str | None = None, extra_claims: dict | None = None
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.jwt_refresh_expire_days)
    payload = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "refresh",
    }
    if organization_id is not None:
        payload["org_id"] = str(organization_id)
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], leeway=10)
    except jwt.PyJWTError:
        return None
