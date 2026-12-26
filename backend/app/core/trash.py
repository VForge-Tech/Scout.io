"""Deleting something so that it can be brought back for a short while.

``delete`` marks the rows with a ``deletion_id`` and queues a job with that id, due
after ``UNDO_WINDOW``. Every session hides marked rows (``app/db/session.py``), so
nothing else has to know about them. ``restore`` clears the mark; the job
(``app/tasks/trash_tasks.py``) removes what still carries it.

Deleting a chatbot marks its sources and policies with the same id, so bringing it
back does not bring back what had been deleted before it.
"""

from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core import jobs
from app.core.config import get_settings
from app.core.memory.knowledge_memory import KnowledgeMemory
from app.core.memory.optimization_memory import OptimizationMemory
from app.db.session import SHOW_DELETED
from app.models import Chatbot, KnowledgeSource, Policy

UNDO_WINDOW = timedelta(minutes=10)
REMOVE = "trash.remove"
KINDS = {"chatbot": Chatbot, "source": KnowledgeSource, "policy": Policy}


def forget_answers(organization_id: UUID) -> None:
    """Drop cached answers and passages, which may quote what was deleted."""
    KnowledgeMemory().purge_org(str(organization_id))
    OptimizationMemory().invalidate_org_cache(str(organization_id))


def _belongings(db: Session, chatbot_id: UUID, deletion_id: UUID | None) -> list:
    return [
        row
        for model in (KnowledgeSource, Policy)
        for row in db.query(model)
        .execution_options(**SHOW_DELETED)
        .filter(model.chatbot_id == chatbot_id, model.deletion_id == deletion_id)
    ]


def delete(db: Session, item: Chatbot | KnowledgeSource | Policy) -> None:
    """Hide an item and queue its removal, in the caller's transaction."""
    deletion_id = uuid4()
    rows = [item] + (_belongings(db, item.id, None) if isinstance(item, Chatbot) else [])
    for row in rows:
        row.deletion_id = deletion_id
    jobs.enqueue(
        db,
        REMOVE,
        {"kind": next(name for name, model in KINDS.items() if isinstance(item, model))},
        organization_id=item.organization_id,
        subject_id=item.id,
        job_id=deletion_id,
        delay=UNDO_WINDOW,
    )
    if any(isinstance(row, KnowledgeSource) for row in rows):
        forget_answers(item.organization_id)


def find(db: Session, kind: str, item_id: UUID, organization_id: UUID, **where):
    """A deleted item that can still be brought back, locked. 404 when there is none."""
    model = KINDS[kind]
    item = (
        db.query(model)
        .execution_options(**SHOW_DELETED)
        .filter(model.id == item_id, model.organization_id == organization_id)
        .filter(model.deletion_id.is_not(None))
        .filter_by(**where)
        .with_for_update()
        .first()
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There is nothing to bring back. It may have been removed for good.",
        )
    return item


def restore(db: Session, item: Chatbot | KnowledgeSource | Policy) -> None:
    """Undo ``delete``, in the caller's transaction."""
    from app.tasks.embedding_tasks import request_sync

    rows = [item]
    if isinstance(item, Chatbot):
        rows += _belongings(db, item.id, item.deletion_id)
    for row in rows:
        row.deletion_id = None
        # A sync that ended meanwhile found no source and cleared the index.
        if (
            isinstance(row, KnowledgeSource)
            and row.sync_status in ("pending", "processing")
            and get_settings().celery_enabled
        ):
            request_sync(db, row)


def deleted_sources(db: Session, organization_id: UUID) -> list[Policy]:
    """A policy that keeps sources out of answers until they leave the index."""
    ids = [
        str(source_id)
        for (source_id,) in db.query(KnowledgeSource.id)
        .execution_options(**SHOW_DELETED)
        .filter(
            KnowledgeSource.organization_id == organization_id,
            KnowledgeSource.deletion_id.is_not(None),
        )
        .order_by(KnowledgeSource.id)
    ]
    return [Policy(policy_type="deleted_sources", rules={"source_ids": ids})] if ids else []
