"""A stand-in for broker and worker: publishes due jobs and does them in turn."""

from app.core import jobs
from app.tasks import (  # noqa: F401  (they register the job kinds)
    analytics_tasks,
    billing_tasks,
    embedding_tasks,
    job_tasks,
    trash_tasks,
    webhook_tasks,
)


def work(add_daily: bool = False) -> list[str]:
    """One pass. Returns how each published job ended."""
    published = []
    jobs.relay(lambda job, _queue: published.append((job.id, job.kind)), add_daily)
    results = []
    for job_id, kind in published:
        try:
            results.append(f"{kind} {jobs.run(job_id)}")
        except Exception as exc:  # noqa: BLE001
            results.append(f"{kind} {type(exc).__name__}")
    return results
