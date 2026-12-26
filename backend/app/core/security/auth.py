from datetime import datetime, timedelta, timezone
from uuid import UUID

import bcrypt
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

settings = get_settings()


# Argon2id with the memory OWASP names for small servers: 19 MiB for each check,
# where the library's own default takes 64 MiB of a 512 MB machine.
_argon2 = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)

# Hashes that no password is known for. The bcrypt one has cost 12.
_NOBODY_ARGON2 = (
    "$argon2id$v=19$m=19456,t=2,p=1$geNc96aVjHZ33KwYcQFJDA"
    "$8SXpNuMo642YlhIwyG+O9+sMePaS3nopVSnXAoT11x4"
)
_NOBODY_BCRYPT = "$2b$12$B27i9OgbsYuG6DNcwPWRNOb7rY0GN5mMOMYL3Kklg9F/5Nf1k6Ai2"


def hash_password(password: str) -> str:
    return _argon2.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed.startswith("$2"):
        try:
            return _argon2.verify(hashed, plain)
        except (VerificationError, InvalidHashError):
            return False
    # Hashed by an earlier release. bcrypt reads 72 bytes, and version 5 raises on
    # longer input instead of ignoring the rest.
    return bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("utf-8"))


def needs_rehash(hashed: str) -> bool:
    return hashed.startswith("$2") or _argon2.check_needs_rehash(hashed)


def check_sign_in(password: str, hashed: str | None) -> bool:
    """Check a password, taking as long when there is no account (``hashed`` is None).

    Both kinds of hash are computed each time. Otherwise the slower bcrypt would tell
    a stranger that an account exists and has not been used for a while.
    """
    hashed = hashed or _NOBODY_ARGON2
    correct = verify_password(password, hashed)
    verify_password(password, _NOBODY_ARGON2 if hashed.startswith("$2") else _NOBODY_BCRYPT)
    return correct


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
