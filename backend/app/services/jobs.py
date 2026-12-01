"""Tiny background job runner (PLAN.md §6.10): a thread pool + the `jobs` table.

Good enough for a local app / user study; swap for arq or Celery if needed.
Progress is written to the DB, and /api/jobs/{id}/stream relays it over SSE.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy import update

from app.core.db import SessionLocal
from app.models import Job, Paper

log = logging.getLogger(__name__)

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pm-job")


class JobReporter:
    """Passed into job functions so they can report progress (0..1) and a message."""

    def __init__(self, job_id: int):
        self.job_id = job_id

    def __call__(self, progress: float, message: str | None = None) -> None:
        with SessionLocal() as db:
            job = db.get(Job, self.job_id)
            if job:
                job.progress = max(0.0, min(1.0, progress))
                if message:
                    job.message = message[:300]
                db.commit()


def create_job(kind: str, target_id: int | None) -> Job:
    with SessionLocal() as db:
        job = Job(kind=kind, target_id=target_id, status="queued", message="Waiting to start…")
        db.add(job)
        db.commit()
        return job


def submit(job: Job, fn: Callable[[JobReporter], None]) -> None:
    def run() -> None:
        with SessionLocal() as db:
            db.execute(update(Job).where(Job.id == job.id).values(status="running"))
            db.commit()
        try:
            fn(JobReporter(job.id))
        except Exception as e:  # noqa: BLE001
            log.exception("Job %s (%s) failed", job.id, job.kind)
            with SessionLocal() as db:
                db.execute(update(Job).where(Job.id == job.id).values(status="failed", error=str(e)[:2000], message="Failed"))
                db.commit()
            return
        with SessionLocal() as db:
            db.execute(update(Job).where(Job.id == job.id).values(status="done", progress=1.0, message="Done"))
            db.commit()

    _pool.submit(run)


def recover_after_restart() -> None:
    """Jobs that were running when the server stopped will never finish; mark them failed."""
    with SessionLocal() as db:
        db.execute(
            update(Job).where(Job.status.in_(["queued", "running"])).values(status="failed", error="Server restarted", message="Interrupted")
        )
        db.execute(
            update(Paper).where(Paper.status.in_(["pending", "fetching", "parsing"])).values(status="failed", error="Interrupted by a server restart. Press Retry.")
        )
        db.commit()
