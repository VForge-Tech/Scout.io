from collections.abc import Generator
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, joinedload

from app.core.ai.slots import answer_slot
from app.core.demo import check_request
from app.core.security import decode_token
from app.core.security.api_key_auth import API_KEY_PREFIX, authenticate_api_key
from app.db.session import bind_organization, bind_platform, get_db, get_db_for_admin
from app.models import Organization, User

security_scheme = HTTPBearer(auto_error=False)
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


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
    user = (
        db.query(User)
        .options(joinedload(User.organization))
        .filter(User.id == UUID(payload["sub"]))
        .first()
    )
    if user is None or not user.is_active:
        return None
    bind_organization(db, user.organization_id)
    return user


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    api_key: str | None = Depends(api_key_scheme),
    db: Session = Depends(get_db),
) -> User:
    """The caller, from a bearer token or an API key.

    A key may also come as the bearer token, which is how the Python SDK sends it.
    """
    bearer = credentials.credentials if credentials else None
    if bearer and bearer.startswith(API_KEY_PREFIX):
        bearer, api_key = None, bearer
    if bearer is None and api_key is None:
        raise _unauthorized("Not authenticated")
    request.state.used_api_key = bearer is None
    user = _user_from_token(bearer, db) if bearer else authenticate_api_key(api_key, db)
    if user is None:
        raise _unauthorized("Invalid or expired credentials")
    # Platform admins keep access, so that they can lift a suspension.
    if user.role != "platform_admin" and user.organization.suspended_at is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="This organization is suspended"
        )
    check_request(request, user, bearer)
    return user


def user_answer_slot(user: User = Depends(get_current_user)) -> Generator[None, None, None]:
    """Hold one of the places for writing answers until the response is sent."""
    with answer_slot(user.organization_id):
        yield


def require_sign_in(request: Request, user: User = Depends(get_current_user)) -> User:
    """A person who signed in. Refuses API keys, so a leaked key cannot make
    more keys, change the second factor or reach billing and platform admin."""
    if request.state.used_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API keys cannot be used here; sign in instead",
        )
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


def require_platform_admin(current_user: User = Depends(require_sign_in)) -> User:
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

