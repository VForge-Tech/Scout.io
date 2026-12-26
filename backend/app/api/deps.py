from collections.abc import Generator
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.db.session import bind_organization, bind_platform, get_db, get_db_for_admin
from app.models import Organization, User

security_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _user_from_token(token: str, db: Session) -> User | None:
    """The active user an access token names, with ``db`` bound to their organization."""
    payload = decode_token(token)
    if payload is None or payload.get("type") != "access" or not payload.get("sub"):
        return None
    # The organization claim is signed, so it can choose the context for the
    # lookup. Tokens without one belong to users without an organization.
    if payload.get("org_id"):
        bind_organization(db, payload["org_id"])
    else:
        bind_platform(db)
    user = db.query(User).filter(User.id == UUID(payload["sub"])).first()
    if user is None or not user.is_active:
        return None
    bind_organization(db, user.organization_id)
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise _unauthorized("Not authenticated")
    user = _user_from_token(credentials.credentials, db)
    if user is None:
        raise _unauthorized("Invalid or expired token")
    return user


def get_db_with_org(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Session:
    """The request's session, limited to the current user's organization.

    It is the session ``current_user`` was loaded with, so a request uses one
    connection and objects from both dependencies can be changed together.
    """
    return db


def get_db_admin() -> Generator[Session, None, None]:
    """A separate session for cross-organization work by platform admins."""
    yield from get_db_for_admin()


def get_current_organization(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Organization:
    org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
    if org is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )
    return org


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user


def require_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    """Require platform admin role for cross-organization operations.

    MFA is mandatory for platform admin accounts; refuse access until enabled.
    """
    if current_user.role != "platform_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform admin privileges required",
        )
    if not current_user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MFA must be enabled before using platform admin features",
        )
    return current_user


def optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    if credentials is None:
        return None
    return _user_from_token(credentials.credentials, db)
