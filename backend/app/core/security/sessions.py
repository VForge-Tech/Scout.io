"""Sign-in sessions: refresh tokens that change on every use and can be revoked.

A refresh token names its session (``sid``) and carries an id (``jti``) that only its
latest version matches. Presenting an older one means it was copied, so the session
ends for everybody who holds a token of it. An access token is not looked up; it runs
out after ``jwt_expiration_minutes``. See docs/decisions/0008-browser-sessions.md.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security.auth import create_access_token, create_refresh_token, decode_token
from app.models import User, UserSession
from app.schemas.auth import TokenResponse

# A second tab, or a client that never got the answer, may repeat the last token.
REPEAT_WITHIN = timedelta(seconds=30)


def _refused() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token",
    )


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)  # SQLite


def _expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=get_settings().jwt_refresh_expire_days)


def _tokens(user: User, session: UserSession) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(
            subject=str(user.id),
            organization_id=user.organization_id,
            extra_claims={"role": user.role},
        ),
        refresh_token=create_refresh_token(
            subject=str(user.id),
            organization_id=user.organization_id,
            extra_claims={"sid": str(session.id), "jti": str(session.token_id)},
        ),
    )


def open_session(db: Session, user: User) -> TokenResponse:
    """Start a session and commit it."""
    session = UserSession(
        id=uuid4(),
        organization_id=user.organization_id,
        user_id=user.id,
        token_id=uuid4(),
        expires_at=_expiry(),
    )
    tokens = _tokens(user, session)
    db.add(session)
    db.commit()
    return tokens


def _claims(token: str) -> dict:
    claims = decode_token(token)
    if claims is None or claims.get("type") != "refresh":
        raise _refused()
    return claims


def renew(db: Session, refresh_token: str) -> TokenResponse:
    """Exchange a refresh token for new tokens. ``db`` must cross organizations."""
    claims = _claims(refresh_token)
    user = db.get(User, UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise _refused()
    if "sid" not in claims:  # from the release before sessions; it runs out by itself
        return open_session(db, user)

    session = db.get(UserSession, UUID(claims["sid"]), with_for_update=True)
    if session is None or session.revoked_at is not None:
        raise _refused()
    now, token_id = datetime.now(timezone.utc), UUID(claims["jti"])
    if token_id == session.token_id:
        session.previous_token_id, session.token_id = session.token_id, uuid4()
        session.rotated_at, session.expires_at = now, _expiry()
    elif not (
        token_id == session.previous_token_id
        and now - _aware(session.rotated_at) < REPEAT_WITHIN
    ):
        session.revoked_at = now
        db.commit()
        raise _refused()
    tokens = _tokens(user, session)
    db.commit()
    return tokens


def close_session(db: Session, refresh_token: str) -> User | None:
    """Revoke the session of a refresh token. Returns whose it was."""
    try:
        claims = _claims(refresh_token)
    except HTTPException:
        return None
    session = db.get(UserSession, UUID(claims["sid"])) if "sid" in claims else None
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return db.get(User, UUID(claims["sub"]))
