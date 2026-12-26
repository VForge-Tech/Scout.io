from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.pagination import MAX_PAGE, Page
from app.api.deps import get_db_admin, get_db_with_org, require_admin, require_platform_admin
from app.core import jobs
from app.core.rate_limit import client_address
from app.db.session import show_deleted
from app.domain.offboarding import OffboardingService
from scripts.seed_demo import seed_demo
from app.models import (
    ApiKey,
    BackgroundJob,
    Chatbot,
    ChatSession,
    KnowledgeSource,
    LLMUsage,
    Message,
    Organization,
    Policy,
    User,
)
from app.schemas.audit_log import AuditLogRead
from app.schemas.job import JobRead
from app.schemas.llm_usage import LLMUsageRead
from app.schemas.offboarding import OffboardConfirm, OffboardPreview, OffboardReport
from app.schemas.organization import OrganizationRead
from app.utils.audit import create_audit_log

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/organizations", response_model=list[OrganizationRead])
def list_organizations(
    page: Page = Depends(),
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    return page.of(db.query(Organization), Organization.created_at, Organization.id)


@router.get("/organizations/{org_id}", response_model=OrganizationRead)
def get_organization(
    org_id: UUID,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )
    return org


@router.patch("/organizations/{org_id}")
def update_organization(
    org_id: UUID,
    payload: dict,
    request: Request,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    changes = dict(payload)
    if "suspended" in changes:
        # Its own column: tenants can replace their configuration.
        suspend = changes.pop("suspended")
        if not isinstance(suspend, bool):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="suspended must be true or false",
            )
        org.suspended_at = datetime.now(timezone.utc) if suspend else None
    # A new dict: changing the loaded one in place is not saved.
    org.configuration = {**(org.configuration or {}), **changes}
    db.commit()

    create_audit_log(
        db,
        action="org_updated",
        user_id=admin.id,
        organization_id=org_id,
        details={"changes": payload},
        ip_address=client_address(request),
    )

    return {"status": "updated", "organization_id": str(org.id)}


@router.delete("/organizations/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_organization(
    org_id: UUID,
    request: Request,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    show_deleted(db)  # those rows have to go as well
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    create_audit_log(
        db,
        action="org_deleted",
        user_id=admin.id,
        organization_id=org_id,
        ip_address=client_address(request),
    )

    db.delete(org)
    db.commit()
    return None


@router.post("/organizations/{org_id}/offboard", response_model=OffboardPreview)
def begin_org_offboard(
    org_id: UUID,
    request: Request,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    """Step 1 of offboarding: return a signed confirmation token + deletion preview.

    Nothing is deleted by this call. The token is short-lived (15 min) and bound
    to this org and this admin; it must be echoed to the confirm endpoint.
    """
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    service = OffboardingService(db)
    token = service.create_confirmation_token(org.id, admin.id)
    preview = service.preview(org)
    preview["confirmation_token"] = token

    create_audit_log(
        db,
        action="org_offboard_requested",
        user_id=admin.id,
        organization_id=org_id,
        details={"organization_name": org.name},
        ip_address=client_address(request),
    )

    return preview


@router.post("/organizations/{org_id}/offboard/confirm", response_model=OffboardReport)
def confirm_org_offboard(
    org_id: UUID,
    payload: OffboardConfirm,
    request: Request,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    """Step 2 of offboarding: verify the signed token, then purge everything.

    Permanently deletes all org-scoped Postgres rows, Qdrant/pgvector vectors,
    org Redis caches and uploaded files. The purge itself is recorded in
    audit_logs (platform-level proof of deletion, kept as an exception).
    """
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    service = OffboardingService(db)
    if not service.verify_confirmation_token(payload.confirmation_token, org.id, admin.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired confirmation token",
        )

    return service.execute(
        org,
        admin_id=admin.id,
        ip_address=client_address(request),
    )


@router.get("/stats")
def get_platform_stats(
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    return {
        "total_organizations": db.query(Organization).count(),
        "total_users": db.query(User).count(),
        "total_chatbots": db.query(Chatbot).count(),
        "total_policies": db.query(Policy).count(),
        "total_knowledge_sources": db.query(KnowledgeSource).count(),
        "total_sessions": db.query(ChatSession).count(),
        "total_messages": db.query(Message).count(),
        "total_api_keys": db.query(ApiKey).count(),
        "total_llm_calls": db.query(LLMUsage).count(),
        "total_tokens_used": db.query(func.sum(LLMUsage.total_tokens)).scalar() or 0,
    }


@router.get("/system-config", response_model=list[dict])
def list_system_config(
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    from app.models import SystemConfig
    configs = db.query(SystemConfig).all()
    return [{"id": str(c.id), "key": c.key, "value": c.value, "description": c.description} for c in configs]


@router.put("/system-config/{key}")
def update_system_config(
    key: str,
    payload: dict,
    request: Request,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    from app.models import SystemConfig
    config = db.query(SystemConfig).filter(SystemConfig.key == key).first()
    if not config:
        config = SystemConfig(key=key, value=payload)
        db.add(config)
    else:
        config.value = payload
    db.commit()

    create_audit_log(
        db, action="system_config.updated", user_id=admin.id,
        details={"key": key, "value": payload},
        ip_address=client_address(request),
    )

    return {"key": key, "value": payload}


@router.get("/audit-logs", response_model=list[AuditLogRead])
def list_audit_logs(
    limit: int = Query(50, ge=1, le=MAX_PAGE),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    from app.models.audit_log import AuditLog

    return (
        db.query(AuditLog)
        .order_by(AuditLog.timestamp.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/llm-usage", response_model=list[LLMUsageRead])
def list_llm_usage(
    limit: int = Query(100, ge=1, le=MAX_PAGE),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    return (
        db.query(LLMUsage)
        .order_by(LLMUsage.timestamp.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/jobs", response_model=list[JobRead])
def list_jobs(
    page: Page = Depends(),
    job_status: Literal["queued", "sent", "running", "done", "dead"] = Query(
        "dead", alias="status"
    ),
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    """Background jobs by status, newest first. "dead" ones are out of attempts."""
    return page.of(
        db.query(BackgroundJob).filter(BackgroundJob.status == job_status),
        BackgroundJob.created_at,
        BackgroundJob.id,
        newest_first=True,
    )


@router.post("/jobs/{job_id}/retry", response_model=JobRead)
def retry_job(
    job_id: UUID,
    request: Request,
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    """Queue a dead job again, with all its attempts."""
    if not jobs.revive(db, job_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a dead job can be retried, and not while a newer one is waiting",
        )
    create_audit_log(
        db, action="job.retried", user_id=admin.id, details={"job_id": str(job_id)},
        ip_address=client_address(request),
    )
    return db.get(BackgroundJob, job_id)


@router.get("/health")
def system_health(
    db: Session = Depends(get_db_admin),
    admin: User = Depends(require_platform_admin),
):
    from app.core.health import check_dependencies

    services = {
        name: (
            {"status": "healthy"}
            if state in ("ok", "skipped")
            else {"status": "unhealthy", "error": state}
        )
        for name, state in check_dependencies().items()
        if name != "self"
    }
    all_healthy = all(s["status"] == "healthy" for s in services.values())

    return {"status": "healthy" if all_healthy else "degraded", "services": services}


@router.post("/seed")
def seed_demo_data(
    request: Request,
    admin: User = Depends(require_platform_admin),
):
    """Seed the demo organization. The password is returned only when it is created."""
    from app.db.session import platform_session

    with platform_session() as db:
        result = seed_demo(db)
    return {"status": "seeded", "details": result}

