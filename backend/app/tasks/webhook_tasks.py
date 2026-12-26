import time

from sqlalchemy.orm import Session

from app.core import jobs
from app.core.net import fetch
from app.core.webhooks import DELIVER, request_body, signed_headers
from app.db.session import release_connection
from app.models import BackgroundJob, Webhook


@jobs.job(DELIVER, "webhooks", max_attempts=8)
def deliver(db: Session, job: BackgroundJob) -> None:
    """Send one event to one address. Anything but a 2xx answer is tried again."""
    webhook = db.get(Webhook, job.subject_id)
    if webhook is None or not webhook.is_active or not webhook.secret:
        return
    release_connection(db, webhook)
    body = request_body(job.payload)
    headers = signed_headers(webhook.secret, job.payload["id"], body, int(time.time()))
    fetch(webhook.url, method="POST", headers=headers, content=body, max_redirects=0)
