"""Durable job queue on the relational DB.

Why a DB queue: the job row *is* the source of truth for document status, so there is no dual write
between a broker and the DB, jobs survive restarts by construction, and per-firm fairness is a query.

Claim protocol (safe with many workers on PostgreSQL or SQLite):
  1. requeue/fail jobs whose lease expired (worker crashed or was killed mid-job),
  2. pick candidates that are queued and due (run_after <= now),
  3. order by the number of jobs that firm already has running (fewest first), then age → a busy firm
     cannot starve others; firms at max_running_jobs_per_firm are skipped entirely,
  4. claim with `UPDATE ... WHERE id = :id AND status = 'queued'` — only one worker can win.

Retries: transient errors re-queue with exponential backoff until max_attempts, then FAILED.
Permanent errors (unreadable file, unsupported content) fail immediately. Never an infinite loop.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import DocStatus, Document, JobEvent, JobStage, JobStatus, ProcessingJob, utcnow

log = logging.getLogger("practice_desk.queue")


def recover_expired_leases(db: Session) -> int:
    now = utcnow()
    n = 0
    for job in db.scalars(
        select(ProcessingJob).where(ProcessingJob.status == JobStatus.running.value, ProcessingJob.lease_expires_at < now)
    ):
        doc = db.get(Document, job.document_id)
        if job.attempts >= job.max_attempts:
            job.status = JobStatus.failed.value
            job.finished_at = now
            job.last_error = "Lease expired (worker stopped) and retry budget exhausted"
            if doc:
                doc.status = DocStatus.failed.value
                doc.failed_stage = "extraction" if job.stage == JobStage.extract.value else "indexing"
                doc.error_code = "worker_lost"
                doc.error_message = job.last_error
            event = "failed"
        else:
            job.status = JobStatus.queued.value
            job.run_after = now
            job.last_error = "Lease expired (worker stopped); re-queued"
            if doc:
                doc.status = DocStatus.queued.value
            event = "lease_expired_requeued"
        job.lease_owner = None
        job.lease_expires_at = None
        db.add(JobEvent(job_id=job.id, document_id=job.document_id, stage=job.stage, event=event, attempt=job.attempts,
                        message=job.last_error))
        n += 1
    if n:
        db.commit()
        log.warning("recovered %d job(s) with expired leases", n)
    return n


def claim_next(db: Session, worker_id: str) -> ProcessingJob | None:
    s = get_settings()
    now = utcnow()
    running = Counter(
        db.scalars(select(ProcessingJob.firm_id).where(ProcessingJob.status == JobStatus.running.value))
    )
    candidates = list(db.scalars(
        select(ProcessingJob)
        .where(ProcessingJob.status == JobStatus.queued.value, ProcessingJob.run_after <= now)
        .order_by(ProcessingJob.run_after, ProcessingJob.created_at)
        .limit(200)
    ))
    candidates = [c for c in candidates if running[c.firm_id] < s.max_running_jobs_per_firm]
    # fairness: fewest running for the firm first, then oldest
    candidates.sort(key=lambda c: (running[c.firm_id], c.run_after, c.created_at))
    for cand in candidates:
        res = db.execute(
            update(ProcessingJob)
            .where(ProcessingJob.id == cand.id, ProcessingJob.status == JobStatus.queued.value)
            .values(
                status=JobStatus.running.value,
                lease_owner=worker_id,
                lease_expires_at=now + timedelta(seconds=s.job_lease_seconds),
                attempts=ProcessingJob.attempts + 1,
                started_at=now,
                updated_at=now,
            )
        )
        if res.rowcount == 1:
            db.execute(update(Document).where(Document.id == cand.document_id).values(status=DocStatus.processing.value, updated_at=now))
            db.commit()
            job = db.get(ProcessingJob, cand.id)
            db.refresh(job)
            db.add(JobEvent(job_id=job.id, document_id=job.document_id, stage=job.stage, event="claimed",
                            attempt=job.attempts, message=f"worker={worker_id}"))
            db.commit()
            return job
        db.rollback()
    return None


def extend_lease(db: Session, job_id: str, worker_id: str) -> None:
    s = get_settings()
    db.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == job_id, ProcessingJob.lease_owner == worker_id, ProcessingJob.status == JobStatus.running.value)
        .values(lease_expires_at=utcnow() + timedelta(seconds=s.job_lease_seconds))
    )
    db.commit()


def backoff_seconds(attempts: int) -> float:
    s = get_settings()
    return s.job_backoff_base_seconds * (2 ** max(0, attempts - 1))
