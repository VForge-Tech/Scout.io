"""Background jobs: written with the change they belong to, run at least once.

A job is a row in ``background_jobs``. ``enqueue`` adds it to the caller's
transaction, so it exists exactly when the change does. ``relay`` publishes due
rows to the broker, which carries only the id. ``run`` claims the row, so a message
delivered twice does nothing the second time, and renews the claim while it works.
Anything unfinished whose ``due_at`` has passed is published again: a retry, a lost
message or a lost worker. See docs/decisions/0006-idempotency.md.
"""

import logging
import random
import threading
import time as clock
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging_config import log_context
from app.db.session import bind_organization, platform_session, release_connection
from app.models import BackgroundJob as Job

logger = logging.getLogger(__name__)

RENEWALS_PER_LEASE = 4
RESEND_AFTER = timedelta(minutes=15)
RETRY_FIRST = timedelta(minutes=1)
RETRY_LONGEST = timedelta(hours=6)
WAIT_FOR_PLACE = timedelta(seconds=10)
BATCH = 100
_RELAY_LOCK = 0x5C0071  # any number no other advisory lock uses


class WorkerLostError(RuntimeError):
    """Every attempt ended without a result, so the job itself may stop workers."""


@dataclass(frozen=True)
class Kind:
    name: str
    run: Callable[[Session, Job], None]
    queue: str
    max_attempts: int
    permanent: tuple[type[Exception], ...]
    on_failure: Callable[[Session, Job, Exception, bool], None] | None
    one_tenant_limited: bool
    daily_at: time | None


KINDS: dict[str, Kind] = {}


def job(
    name: str,
    queue: str,
    *,
    max_attempts: int = 4,
    permanent: tuple[type[Exception], ...] = (),
    on_failure: Callable[[Session, Job, Exception, bool], None] | None = None,
    one_tenant_limited: bool = False,
    daily_at: time | None = None,
):
    """Register the function that does jobs of this kind.

    It gets a session bound to the job's organization. What it leaves uncommitted
    is committed together with the end of the job. ``on_failure`` gets the error and
    whether it was the last attempt. Errors in ``permanent`` are not retried.
    ``daily_at`` (UTC) adds one job a day with ``{"day": "YYYY-MM-DD"}``.
    """

    def register(run: Callable[[Session, Job], None]):
        KINDS[name] = Kind(
            name, run, queue, max_attempts, permanent, on_failure, one_tenant_limited, daily_at
        )
        return run

    return register


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lease() -> timedelta:
    return timedelta(seconds=get_settings().job_lease_seconds)


def enqueue(
    db: Session,
    kind: str,
    payload: dict,
    organization_id: UUID | None = None,
    subject_id: UUID | None = None,
    unique_key: str | None = None,
    job_id: UUID | None = None,
    delay: timedelta = timedelta(0),
) -> UUID | None:
    """Add a job to the caller's transaction.

    Returns None when an unfinished job with the same ``unique_key`` exists.
    """
    insert = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}[
        db.get_bind().dialect.name
    ]
    job_id = job_id or uuid4()
    added = db.execute(
        insert(Job)
        .values(
            id=job_id,
            organization_id=organization_id,
            kind=kind,
            subject_id=subject_id,
            payload=payload,
            unique_key=unique_key,
            status="queued",
            attempts=0,
            due_at=_now() + delay,
            created_at=_now(),
        )
        .on_conflict_do_nothing()
    )
    if not added.rowcount:
        return None
    # The line of the request that added it; the worker logs the same job_id.
    logger.info("job_added", extra={"job_id": str(job_id), "job_kind": kind})
    return job_id


def revive(db: Session, job_id: UUID) -> bool:
    """Queue a dead job again. False when it is not dead, or a newer one took its place."""
    try:
        revived = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "dead")
            .values(status="queued", attempts=0, due_at=_now(), finished_at=None)
            .execution_options(synchronize_session=False)
        ).rowcount
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    return bool(revived)


def _add_daily(db: Session) -> None:
    now = _now()
    for kind in KINDS.values():
        if kind.daily_at is None or now.time() < kind.daily_at:
            continue
        day = now.date().isoformat()
        key = f"{kind.name}:{day}"
        # Finished ones count too; they are kept for days.
        if db.query(Job.id).filter(Job.kind == kind.name, Job.unique_key == key).first() is None:
            enqueue(db, kind.name, {"day": day}, unique_key=key)


def relay(publish: Callable[[Job, str], None], add_daily: bool = True) -> int:
    """Publish due jobs. Returns how many rows it handled.

    One relay works at a time, however many workers run it. Rows are marked before
    they are published and become visible after, so a worker that gets the message
    first waits for the mark instead of losing its claim to it.
    """
    with platform_session() as db:
        if db.get_bind().dialect.name == "postgresql" and not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _RELAY_LOCK}
        ):
            return 0
        if add_daily:
            _add_daily(db)
        now = _now()
        limited = [k.name for k in KINDS.values() if k.one_tenant_limited]
        busy = Counter(
            dict(
                db.query(Job.organization_id, func.count())
                .filter(
                    Job.finished_at.is_(None),
                    Job.kind.in_(limited),
                    Job.status.in_(("sent", "running")),
                    Job.due_at > now,
                )
                .group_by(Job.organization_id)
                .all()
            )
        )
        # A kind this release does not know belongs to a newer one.
        due = (
            db.query(Job)
            .filter(Job.finished_at.is_(None), Job.due_at <= now, Job.kind.in_(list(KINDS)))
            .order_by(Job.due_at)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
            .all()
        )
        ready = []
        for row in due:
            if KINDS[row.kind].one_tenant_limited:
                if busy[row.organization_id] >= get_settings().max_syncs_per_organization:
                    row.due_at = now + WAIT_FOR_PLACE
                    continue
                busy[row.organization_id] += 1
            ready.append((row, row.status, row.due_at))
            row.status, row.due_at = "sent", now + RESEND_AFTER
        db.flush()
        failure = None
        for row, status, due_at in ready:
            if failure is None:
                try:
                    publish(row, KINDS[row.kind].queue)
                    continue
                except Exception as exc:  # noqa: BLE001
                    failure = exc
            row.status, row.due_at = status, due_at
        db.commit()
    if failure is not None:
        raise failure
    return len(due)


def _claim(db: Session, job_id: UUID) -> Job | None:
    now = _now()
    taken = db.execute(
        update(Job)
        .where(
            Job.id == job_id,
            Job.finished_at.is_(None),
            or_(Job.status == "sent", Job.due_at <= now),
        )
        .values(status="running", lease=uuid4(), attempts=Job.attempts + 1, due_at=now + _lease())
        .execution_options(synchronize_session=False)
    ).rowcount
    if not taken:
        db.rollback()
        return None
    claimed = db.get(Job, job_id)
    release_connection(db, claimed)
    return claimed


def _settle(db: Session, claimed: Job, **values) -> bool:
    """Commit the session with the job's new state, or nothing if the claim was lost."""
    ours = db.execute(
        update(Job)
        .where(Job.id == claimed.id, Job.lease == claimed.lease, Job.status == "running")
        .values(lease=None, **values)
        .execution_options(synchronize_session=False)
    ).rowcount
    if not ours:
        db.rollback()
        logger.warning("Job %s was taken over; dropping this result", claimed.id)
        return False
    if KINDS[claimed.kind].one_tenant_limited:
        # Its place is free, so the longest waiting one need not wait for its next turn.
        waiting = (
            select(Job.id)
            .where(
                Job.organization_id == claimed.organization_id,
                Job.kind == claimed.kind,
                Job.status == "queued",
                Job.attempts == 0,
                Job.due_at > _now(),  # not one that is about to start
            )
            .order_by(Job.created_at)
            .limit(1)
        )
        db.execute(
            update(Job)
            .where(Job.id.in_(waiting), Job.status == "queued")
            .values(due_at=_now())
            .execution_options(synchronize_session=False)
        )
    db.commit()
    return True


@contextmanager
def _renewed(claimed: Job) -> Iterator[None]:
    """Keep the claim while the job runs, from a thread of its own."""
    stop = threading.Event()

    def renew() -> None:
        while not stop.wait(_lease().total_seconds() / RENEWALS_PER_LEASE):
            try:
                with platform_session() as db:
                    db.execute(
                        update(Job)
                        .where(Job.id == claimed.id, Job.lease == claimed.lease)
                        .values(due_at=_now() + _lease())
                        .execution_options(synchronize_session=False)
                    )
                    db.commit()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not renew job %s: %s", claimed.id, type(exc).__name__)

    thread = threading.Thread(target=renew, daemon=True, name="job-renewal")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(5)


def _retry_after(attempts: int) -> timedelta:
    wait = min(RETRY_FIRST * 4 ** (attempts - 1), RETRY_LONGEST)
    return wait * random.uniform(0.9, 1.1)


def run(job_id: UUID) -> str:
    """Do one job. Raises what the job raised, after recording it."""
    with log_context(job_id=str(job_id)) as context, platform_session() as db:
        claimed = _claim(db, job_id)
        if claimed is None:
            return "skipped"
        kind = KINDS[claimed.kind]
        context["job_kind"] = kind.name
        if claimed.organization_id:
            bind_organization(db, claimed.organization_id)
        try:
            if claimed.attempts > kind.max_attempts:
                raise WorkerLostError("Every worker that ran this job stopped before the end")
            with _renewed(claimed):
                kind.run(db, claimed)
            settled = _settle(db, claimed, status="done", finished_at=_now(), error=None)
            return "done" if settled else "lost"
        except Exception as exc:
            db.rollback()
            final = claimed.attempts >= kind.max_attempts or isinstance(exc, kind.permanent)
            if kind.on_failure:
                kind.on_failure(db, claimed, exc, final)
            now = _now()
            _settle(
                db,
                claimed,
                error=f"{type(exc).__name__}: {exc}"[:2000],
                **(
                    {"status": "dead", "finished_at": now}
                    if final
                    else {"status": "queued", "due_at": now + _retry_after(claimed.attempts)}
                ),
            )
            raise


def relay_forever(publish: Callable[[Job, str], None], stop: threading.Event) -> None:
    """The loop every worker runs beside its work."""
    wait, daily_checked = 1.0, 0.0
    while not stop.wait(wait):
        add_daily = clock.monotonic() - daily_checked > 60
        try:
            handled = relay(publish, add_daily)
            wait = 0.05 if handled == BATCH else 1.0
            if add_daily:
                daily_checked = clock.monotonic()
        except Exception as exc:  # noqa: BLE001
            wait = min(max(wait, 1.0) * 2, 30.0)
            logger.warning("Jobs are waiting; next try in %.0f s: %s", wait, type(exc).__name__)
