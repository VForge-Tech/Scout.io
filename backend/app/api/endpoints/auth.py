import hashlib
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_db_admin
from app.core import demo
from app.core.config import get_settings
from app.core.rate_limit import Attempts, client_address, limit_address
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.session import bind_organization, bind_platform
from app.models import Organization, User
from app.schemas.auth import (
    DemoSession,
    LoginRequest,
    MfaRequiredResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from app.utils.audit import create_audit_log

router = APIRouter(prefix="/auth", tags=["auth"])

# A valid bcrypt hash (cost 12) that no password is known for.
NO_ACCOUNT_HASH = "$2b$12$B27i9OgbsYuG6DNcwPWRNOb7rY0GN5mMOMYL3Kklg9F/5Nf1k6Ai2"


@router.post(
    "/register",
    response_model=TokenResponse,
    dependencies=[Depends(limit_address("register", "rate_limit_register"))],
)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db_admin),
):
    """Create a new organization and its first (admin) user, then auto-login.

    Uses the platform-admin bypass session so the bootstrap rows can be
    inserted under RLS before any org-scoped context exists.
    """
    if not get_settings().registration_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="New accounts are not open on this server.",
        )
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    org = Organization(
        name=payload.organization_name or f"{payload.full_name or payload.email} Org"
    )
    db.add(org)
    db.flush()

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        organization_id=org.id,
        role="admin",
    )
    db.add(user)
    db.flush()

    org_id = org.id
    user_id = user.id
    user_role = user.role

    create_audit_log(
        db, action="user.register", user_id=user_id,
        organization_id=org_id,
        ip_address=client_address(request),
    )

    access_token = create_access_token(
        subject=str(user_id),
        organization_id=org_id,
        extra_claims={"role": user_role},
    )
    refresh_token = create_refresh_token(
        subject=str(user_id),
        organization_id=org_id,
    )

    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post(
    "/demo",
    response_model=DemoSession,
    dependencies=[Depends(limit_address("demo-sign-in", "rate_limit_demo_sign_in"))],
)
def enter_demo(db: Session = Depends(get_db)):
    """A 30 minute session in the read-only demo organization, without an account."""
    if not get_settings().demo_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="There is no demo on this server."
        )
    bind_organization(db, demo.DEMO_ORG_ID)
    if db.query(User.id).filter(User.id == demo.DEMO_USER_ID).first() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The demo is still being prepared. Try again in a minute.",
            headers={"Retry-After": "30"},
        )
    return DemoSession(access_token=demo.visitor_token(), expires_in=demo.SESSION_MINUTES * 60)


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "organization_id": user.organization_id,
        "is_active": user.is_active,
    }


@router.post("/login", dependencies=[Depends(limit_address("login", "rate_limit_login"))])
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    bind_platform(db)  # the organization is not known until the account is found
    account = hashlib.sha256(payload.email.lower().encode()).hexdigest()
    settings = get_settings()
    # Two counts: a strict one for this address, so that a stranger cannot lock
    # the owner out, and a loose one for guesses spread over many addresses.
    attempts = [
        Attempts(
            "login-account-address",
            f"{account}:{client_address(request)}",
            settings.login_failures_per_address,
        ),
        Attempts("login-account", account, settings.login_failures_per_account),
    ]
    for counter in attempts:
        counter.check()

    user = db.query(User).filter(User.email == payload.email).first()
    # Hash either way, so the response time does not tell whether the account exists.
    correct = verify_password(payload.password, user.hashed_password if user else NO_ACCOUNT_HASH)
    if not user or not correct:
        for counter in attempts:
            counter.failed()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    attempts[0].clear()

    if user.mfa_enabled:
        mfa_token = create_access_token(
            subject=str(user.id),
            extra_claims={"type": "mfa_verify"},
        )
        return MfaRequiredResponse(mfa_required=True, mfa_token=mfa_token)

    access_token = create_access_token(
        subject=str(user.id),
        organization_id=user.organization_id,
        extra_claims={"role": user.role},
    )
    refresh_token = create_refresh_token(
        subject=str(user.id),
        organization_id=user.organization_id,
    )

    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)):
    token_data = decode_token(payload.refresh_token)
    if token_data is None or token_data.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    bind_platform(db)
    user = db.query(User).filter(User.id == UUID(token_data["sub"])).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    access_token = create_access_token(
        subject=str(user.id),
        organization_id=user.organization_id,
        extra_claims={"role": user.role},
    )
    refresh_token = create_refresh_token(
        subject=str(user.id),
        organization_id=user.organization_id,
    )

    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: RefreshRequest, request: Request, db: Session = Depends(get_db)):
    token_data = decode_token(payload.refresh_token)
    if token_data and token_data.get("type") == "refresh":
        from app.models import User as UserModel
        bind_platform(db)
        user = db.query(UserModel).filter(UserModel.id == UUID(token_data["sub"])).first()
        if user:
            create_audit_log(
                db, action="user.logout", user_id=user.id,
                organization_id=user.organization_id,
                ip_address=client_address(request),
            )
    return None
