import logging
from datetime import datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.celery_app import celery_app
from app.core import jobs
from app.models import BackgroundJob, IdempotencyKey, InboundEvent, UserSession

logger = logging.getLogger(__name__)


@celery_app.task
def run_job(job_id: str) -> str:
    return jobs.run(UUID(job_id))


@jobs.job("cleanup", "celery", daily_at=time(4, 0))
def clean_up(db: Session, _job: BackgroundJob) -> None:
    """Delete bookkeeping nobody needs any more."""
    now = datetime.now(timezone.utc)
    for old in (
        db.query(BackgroundJob).filter(
            BackgroundJob.status == "done", BackgroundJob.finished_at < now - timedelta(days=7)
        ),
        db.query(BackgroundJob).filter(
            BackgroundJob.status == "dead", BackgroundJob.finished_at < now - timedelta(days=30)
        ),
        db.query(IdempotencyKey).filter(IdempotencyKey.created_at < now - timedelta(days=1)),
        db.query(UserSession).filter(UserSession.expires_at < now),
        db.query(InboundEvent).filter(InboundEvent.received_at < now - timedelta(days=90)),
    ):
        old.delete(synchronize_session=False)
