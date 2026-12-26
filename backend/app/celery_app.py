"""The one Celery application. Start workers with ``celery -A app.celery_app worker``.

``-Q`` chooses queues; without it a worker takes all of them. No beat process is
needed: the relay adds the daily jobs. See docs/decisions/0002-message-broker.md.
"""

import tempfile
import threading
from pathlib import Path

from celery import Celery, signals
from kombu import Exchange, Queue

from app.core.config import get_settings
from app.core.metrics import register_celery_metrics
from app.core.telemetry import setup_error_reports, setup_traces

settings = get_settings()
register_celery_metrics()

# "celery" is the default queue, and the one the previous release used.
QUEUES = ("celery", "ingestion", "webhooks", "billing", "analytics")
_rabbitmq = settings.celery_broker_url.startswith(("amqp", "pyamqp"))
# The database decides whether a job runs again, so a message that keeps coming
# back is dropped early.
_arguments = {"x-queue-type": "quorum", "x-delivery-limit": 5} if _rabbitmq else None

celery_app = Celery(
    "scout",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend or None,
    include=[
        "app.tasks.analytics_tasks",
        "app.tasks.billing_tasks",
        "app.tasks.embedding_tasks",
        "app.tasks.health",
        "app.tasks.job_tasks",
        "app.tasks.trash_tasks",
        "app.tasks.webhook_tasks",
    ],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_ignore_result=True,
    task_default_queue="celery",
    task_queues=[
        Queue(name, Exchange(name, type="direct"), routing_key=name, queue_arguments=_arguments)
        for name in QUEUES
    ],
    task_default_queue_type="quorum" if _rabbitmq else "classic",
    # A message stays with the broker until its job ended, one per process, so
    # another worker gets the ones a stopped worker had not started.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # Below RabbitMQ's 30 minutes for an unacknowledged message.
    task_soft_time_limit=24 * 60,
    task_time_limit=25 * 60,
    broker_connection_timeout=5,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"confirm_publish": True} if _rabbitmq else {},
)

_stop_relay = threading.Event()


def publish(job, queue: str) -> None:
    from app.tasks.job_tasks import run_job

    run_job.apply_async(args=[str(job.id)], queue=queue, retry=False, confirm_timeout=5)


@signals.setup_logging.connect
def _json_logs(**_):
    from app.core.logging_config import setup_logging

    setup_logging()


@signals.celeryd_init.connect
def _error_reports(**_):
    setup_error_reports()


# For the health check in the Compose files: old when the worker lost the broker, hangs
# or never started.
ALIVE = Path(tempfile.gettempdir()) / "scout-worker-alive"


@signals.heartbeat_sent.connect
def _still_alive(**_):
    ALIVE.touch()


@signals.worker_ready.connect
def _start_relay(**_):
    from app.core.jobs import relay_forever

    threading.Thread(
        target=relay_forever, args=(publish, _stop_relay), daemon=True, name="job-relay"
    ).start()


@signals.worker_shutting_down.connect
def _end_relay(**_):
    _stop_relay.set()


@signals.worker_process_init.connect
def _own_connections(**_):
    """A forked process must not use the database connections of its parent."""
    from app.db.session import engine

    engine.dispose(close=False)
    setup_traces("scout-worker")  # its sending thread does not survive a fork
