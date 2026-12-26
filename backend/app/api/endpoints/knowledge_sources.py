from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_with_org
from app.api.idempotency import Once
from app.api.pagination import Page
from app.core import trash
from app.core.billing.limits import assert_knowledge_source_limit
from app.core.config import get_settings
from app.models import BackgroundJob, Chatbot, KnowledgeSource, User
from app.schemas.knowledge_source import (
    KnowledgeSourceCreate,
    KnowledgeSourceRead,
    KnowledgeSourceUpdate,
)
from app.tasks.embedding_tasks import request_sync

router = APIRouter(tags=["knowledge-sources"])


def _get_chatbot(db: Session, chatbot_id: UUID, user: User) -> Chatbot:
    chatbot = (
        db.query(Chatbot)
        .filter(
            Chatbot.id == chatbot_id,
            Chatbot.organization_id == user.organization_id,
        )
        .first()
    )
    if not chatbot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chatbot not found",
        )
    return chatbot


def _get_source(
    db: Session, source_id: UUID, org_id: UUID, lock: bool = False
) -> KnowledgeSource:
    query = db.query(KnowledgeSource).filter(
        KnowledgeSource.id == source_id,
        KnowledgeSource.organization_id == org_id,
    )
    source = (query.with_for_update() if lock else query).first()
    if not source:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Knowledge source not found",
        )
    return source


@router.get(
    "/chatbots/{chatbot_id}/knowledge-sources",
    response_model=list[KnowledgeSourceRead],
)
def list_knowledge_sources(
    chatbot_id: UUID,
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    return page.of(
        db.query(KnowledgeSource).filter(
            KnowledgeSource.organization_id == user.organization_id,
            KnowledgeSource.chatbot_id == chatbot_id,
        ),
        KnowledgeSource.created_at,
        KnowledgeSource.id,
    )


@router.get("/knowledge-sources", response_model=list[KnowledgeSourceRead])
def list_organization_knowledge_sources(
    page: Page = Depends(),
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """The sources of every chatbot, so a page needs one request instead of one per chatbot."""
    return page.of(
        db.query(KnowledgeSource).filter(KnowledgeSource.organization_id == user.organization_id),
        KnowledgeSource.created_at,
        KnowledgeSource.id,
    )


@router.post(
    "/chatbots/{chatbot_id}/knowledge-sources",
    response_model=KnowledgeSourceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_knowledge_source(
    chatbot_id: UUID,
    payload: KnowledgeSourceCreate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
    once: Once = Depends(),
):
    _get_chatbot(db, chatbot_id, user)
    from app.models import Organization

    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    assert_knowledge_source_limit(db, org)
    config = payload.config or {}
    if payload.connector_type:
        config["_connector_type"] = payload.connector_type
    source = KnowledgeSource(
        organization_id=user.organization_id,
        chatbot_id=chatbot_id,
        source_type=payload.source_type,
        uri=payload.uri,
        config=config,
    )
    db.add(source)
    db.flush()
    db.refresh(source)
    created = KnowledgeSourceRead.model_validate(source)
    once.save(created, status.HTTP_201_CREATED)
    db.commit()
    return created


@router.get(
    "/chatbots/{chatbot_id}/knowledge-sources/{source_id}",
    response_model=KnowledgeSourceRead,
)
def get_knowledge_source(
    chatbot_id: UUID,
    source_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    return _get_source(db, source_id, user.organization_id)


@router.put(
    "/chatbots/{chatbot_id}/knowledge-sources/{source_id}",
    response_model=KnowledgeSourceRead,
)
def update_knowledge_source(
    chatbot_id: UUID,
    source_id: UUID,
    payload: KnowledgeSourceUpdate,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    _get_chatbot(db, chatbot_id, user)
    source = _get_source(db, source_id, user.organization_id)
    update_data = payload.model_dump(exclude_unset=True)
    if "connector_type" in update_data:
        cfg = dict(source.config or {})
        if update_data["connector_type"]:
            cfg["_connector_type"] = update_data.pop("connector_type")
        else:
            cfg.pop("_connector_type", None)
            update_data.pop("connector_type")
        source.config = cfg
    for field, value in update_data.items():
        setattr(source, field, value)
    db.commit()
    db.refresh(source)
    return source


@router.delete(
    "/chatbots/{chatbot_id}/knowledge-sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_knowledge_source(
    chatbot_id: UUID,
    source_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Delete a source. It leaves answers at once; ``restore`` works for ten minutes."""
    _get_chatbot(db, chatbot_id, user)
    # Locked, so that a sync that is ending waits and then sees the source is gone.
    trash.delete(db, _get_source(db, source_id, user.organization_id, lock=True))
    db.commit()
    return None


@router.post(
    "/chatbots/{chatbot_id}/knowledge-sources/{source_id}/restore",
    response_model=KnowledgeSourceRead,
)
def restore_knowledge_source(
    chatbot_id: UUID,
    source_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
):
    """Bring back a source deleted in the last ten minutes."""
    _get_chatbot(db, chatbot_id, user)
    source = trash.find(db, "source", source_id, user.organization_id)
    assert_knowledge_source_limit(db, user.organization)
    trash.restore(db, source)
    db.commit()
    db.refresh(source)
    return source


@router.post(
    "/chatbots/{chatbot_id}/knowledge-sources/{source_id}/sync",
    response_model=dict,
)
def sync_knowledge_source(
    chatbot_id: UUID,
    source_id: UUID,
    db: Session = Depends(get_db_with_org),
    user: User = Depends(get_current_user),
    once: Once = Depends(),
):
    """Queue a sync. While one is waiting, asking again changes nothing.

    ``sync_status`` of the source goes from "pending" to "processing" and ends as
    "completed", or as "failed" with the reason in ``sync_error``.
    """
    _get_chatbot(db, chatbot_id, user)
    source = _get_source(db, source_id, user.organization_id)

    if not get_settings().celery_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Celery ingestion is disabled; cannot trigger sync",
        )

    job_id = request_sync(db, source)
    answer = {"status": "dispatched", "source_id": str(source_id), "task_id": str(job_id)}
    if job_id is None:
        waiting = (
            db.query(BackgroundJob.id, BackgroundJob.status)
            .filter(BackgroundJob.subject_id == source_id, BackgroundJob.finished_at.is_(None))
            .first()
        )
        # It may have read the old content already, so this is not the same sync.
        if waiting is None or waiting.status == "running":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This source is being synced. Try again when it has finished.",
            )
        answer |= {"status": "already_queued", "task_id": str(waiting.id)}
    once.save(answer)
    db.commit()
    return answer
