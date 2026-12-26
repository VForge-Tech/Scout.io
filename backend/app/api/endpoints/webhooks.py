from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org
from app.api.idempotency import Once
from app.api.pagination import Page
from app.core.webhooks import DELIVER, new_secret
from app.models import BackgroundJob, User, Webhook
from app.schemas.webhook import DeliveryRead, WebhookCreate, WebhookRead, WebhookWithSecret
from app.utils.audit import create_audit_log

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _get_webhook(db: Session, webhook_id: UUID, user: User) -> Webhook:
    webhook = (
        db.query(Webhook)
        .filter(
            Webhook.id == webhook_id,
            Webhook.organization_id == user.organization_id,
        )
        .first()
    )
    if not webhook:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Webhook not found",
        )
    return webhook


@router.post("", response_model=WebhookWithSecret, status_code=status.HTTP_201_CREATED)
def create_webhook(
    payload: WebhookCreate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
    once: Once = Depends(),
):
    webhook = Webhook(
        organization_id=user.organization_id,
        url=payload.url,
        events=payload.events,
        secret=new_secret(),
    )
    db.add(webhook)
    db.flush()
    db.refresh(webhook)
    created = WebhookWithSecret.model_validate(webhook)
    once.save(created, status.HTTP_201_CREATED)
    db.commit()

    create_audit_log(
        db, action="webhook.created", user_id=user.id,
        organization_id=user.organization_id,
        details={"webhook_id": str(webhook.id), "url": payload.url},
    )

    return created


@router.get("", response_model=list[WebhookRead])
def list_webhooks(
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    return page.of(
        db.query(Webhook).filter(
            Webhook.organization_id == user.organization_id,
            Webhook.is_active.is_(True),
        ),
        Webhook.created_at,
        Webhook.id,
    )


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_webhook(
    webhook_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    webhook = _get_webhook(db, webhook_id, user)
    webhook.is_active = False
    db.commit()

    create_audit_log(
        db, action="webhook.deleted", user_id=user.id,
        organization_id=user.organization_id,
        details={"webhook_id": str(webhook_id)},
    )
    return None


@router.post("/{webhook_id}/secret", response_model=WebhookWithSecret)
def replace_webhook_secret(
    webhook_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """A new secret at once. Webhooks from before signing existed need one to get events."""
    webhook = _get_webhook(db, webhook_id, user)
    webhook.secret = new_secret()
    db.commit()
    db.refresh(webhook)
    replaced = WebhookWithSecret.model_validate(webhook)
    create_audit_log(
        db, action="webhook.secret_replaced", user_id=user.id,
        organization_id=user.organization_id,
        details={"webhook_id": str(webhook_id)},
    )
    return replaced


@router.get("/{webhook_id}/deliveries", response_model=list[DeliveryRead])
def list_deliveries(
    webhook_id: UUID,
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Newest first. Delivered events are listed for 7 days, given-up ones for 30."""
    _get_webhook(db, webhook_id, user)
    rows = page.of(
        db.query(BackgroundJob).filter(
            BackgroundJob.organization_id == user.organization_id,
            BackgroundJob.subject_id == webhook_id,
            BackgroundJob.kind == DELIVER,
        ),
        BackgroundJob.created_at,
        BackgroundJob.id,
        newest_first=True,
    )
    return [
        DeliveryRead(
            id=row.id,
            event_id=row.payload["id"],
            event_type=row.payload["type"],
            status=row.status,
            attempts=row.attempts,
            error=row.error,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )
        for row in rows
    ]
