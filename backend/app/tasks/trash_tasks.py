"""Removing what was deleted and not brought back in time."""

from sqlalchemy.orm import Session

from app.core import jobs, trash
from app.core.knowledge.engine import KnowledgeEngine
from app.db.session import show_deleted
from app.models import BackgroundJob, Chatbot, KnowledgeSource


@jobs.job(trash.REMOVE, "ingestion")
def remove(db: Session, job: BackgroundJob) -> None:
    show_deleted(db)
    # Locked, so that a restore either comes first or finds nothing.
    item = db.get(trash.KINDS[job.payload["kind"]], job.subject_id, with_for_update=True)
    if item is None or item.deletion_id != job.id:  # restored, or gone with its chatbot
        return
    sources = [item] if isinstance(item, KnowledgeSource) else []
    if isinstance(item, Chatbot):
        sources = db.query(KnowledgeSource).filter(KnowledgeSource.chatbot_id == item.id).all()
    if sources:
        # Vectors first: if the store is down the job fails and is tried again.
        engine = KnowledgeEngine()
        for source in sources:
            engine.delete_source_data(str(source.id))
        trash.forget_answers(item.organization_id)
    db.delete(item)
