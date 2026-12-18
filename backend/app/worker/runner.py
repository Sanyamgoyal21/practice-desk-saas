"""Worker process: claims jobs, runs stages, records transitions. Run with `python -m app.worker`."""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import traceback
from datetime import timedelta

from ..config import get_settings
from ..db import SessionLocal
from ..models import DocStatus, Document, JobEvent, JobStage, JobStatus, ProcessingJob, utcnow
from ..pipeline.stages import after_publish, run_extract, run_index
from ..pipeline.types import ExtractionError, TransientError
from .queue import backoff_seconds, claim_next, extend_lease, recover_expired_leases

log = logging.getLogger("practice_desk.worker")
STAGE_FAIL_NAME = {JobStage.extract.value: "extraction", JobStage.index.value: "indexing"}


class Heartbeat(threading.Thread):
    def __init__(self, job_id: str, worker_id: str, every: float):
        super().__init__(daemon=True)
        self.job_id, self.worker_id, self.every = job_id, worker_id, every
        self.stop_evt = threading.Event()

    def run(self):
        while not self.stop_evt.wait(self.every):
            db = SessionLocal()
            try:
                extend_lease(db, self.job_id, self.worker_id)
            except Exception:  # pragma: no cover
                log.exception("heartbeat failed")
            finally:
                db.close()


def _event(db, job: ProcessingJob, event: str, message: str | None = None):
    db.add(JobEvent(job_id=job.id, document_id=job.document_id, stage=job.stage, event=event, attempt=job.attempts, message=message))


def process_job(job_id: str, worker_id: str) -> str:
    """Run the job from its current stage to completion or failure. Returns the final job status."""
    s = get_settings()
    hb = Heartbeat(job_id, worker_id, max(5.0, s.job_lease_seconds / 3))
    hb.start()
    db = SessionLocal()
    try:
        while True:
            job = db.get(ProcessingJob, job_id)
            doc = db.get(Document, job.document_id)
            if doc is None:  # deleted while queued
                return "cancelled"
            stage = job.stage
            try:
                if stage == JobStage.extract.value:
                    stats = run_extract(db, doc, job)
                    job.stage = JobStage.index.value
                    _event(db, job, "stage_succeeded", f"extract: {stats}")
                    db.commit()
                    log.info("doc=%s extract ok %s", doc.id, stats)
                    continue
                if stage == JobStage.index.value:
                    stats = run_index(db, doc, job)
                    job.stage = JobStage.done.value
                    job.status = JobStatus.succeeded.value
                    job.finished_at = utcnow()
                    job.lease_owner = None
                    job.lease_expires_at = None
                    job.last_error = None
                    _event(db, job, "stage_succeeded", f"index: {stats}")
                    db.commit()  # ← READY + index_version bump become visible together here
                    after_publish(db, doc)
                    log.info("doc=%s READY %s", doc.id, stats)
                    return job.status
                return job.status
            except ExtractionError as e:
                db.rollback()
                job = db.get(ProcessingJob, job_id)
                doc = db.get(Document, job.document_id)
                _fail(db, job, doc, e.code, e.message)
                return job.status
            except Exception as e:  # TransientError and unexpected errors are retried (bounded)
                db.rollback()
                job = db.get(ProcessingJob, job_id)
                doc = db.get(Document, job.document_id)
                transient = isinstance(e, TransientError)
                msg = str(e) if transient else f"Unexpected error: {e.__class__.__name__}: {e}"
                if not transient:
                    log.error("doc=%s unexpected error\n%s", job.document_id, traceback.format_exc())
                if job.attempts >= job.max_attempts:
                    _fail(db, job, doc, "retries_exhausted" if transient else "internal_error",
                          f"{msg} (gave up after {job.attempts} attempts)")
                    return job.status
                delay = backoff_seconds(job.attempts)
                job.status = JobStatus.queued.value
                job.run_after = utcnow() + timedelta(seconds=delay)
                job.last_error = msg
                job.lease_owner = None
                job.lease_expires_at = None
                if doc:
                    doc.status = DocStatus.queued.value
                _event(db, job, "retry_scheduled", f"{msg}; retry in {delay:.0f}s (attempt {job.attempts}/{job.max_attempts})")
                db.commit()
                log.warning("doc=%s stage=%s transient failure, retry in %.0fs: %s", job.document_id, stage, delay, msg)
                return job.status
    finally:
        hb.stop_evt.set()
        db.close()


def _fail(db, job: ProcessingJob, doc: Document | None, code: str, message: str) -> None:
    job.status = JobStatus.failed.value
    job.finished_at = utcnow()
    job.last_error = message
    job.lease_owner = None
    job.lease_expires_at = None
    if doc:
        doc.status = DocStatus.failed.value
        doc.failed_stage = STAGE_FAIL_NAME.get(job.stage, job.stage)
        doc.error_code = code
        doc.error_message = message
    _event(db, job, "failed", f"{code}: {message}")
    db.commit()
    log.warning("doc=%s FAILED at %s: %s", job.document_id, job.stage, message)


def run_once(worker_id: str) -> bool:
    """Claim and process a single job. Returns True if a job was processed."""
    db = SessionLocal()
    try:
        recover_expired_leases(db)
        job = claim_next(db, worker_id)
    finally:
        db.close()
    if job is None:
        return False
    process_job(job.id, worker_id)
    return True


def drain(worker_id: str = "inline", max_jobs: int = 1000, wait_for_scheduled: bool = True, timeout: float = 600) -> int:
    """Process jobs until the queue is empty (tests / seeding). Waits for scheduled retries if asked."""
    n = 0
    deadline = time.time() + timeout
    while n < max_jobs and time.time() < deadline:
        if run_once(worker_id):
            n += 1
            continue
        if not wait_for_scheduled:
            break
        db = SessionLocal()
        try:
            pending = db.query(ProcessingJob).filter(ProcessingJob.status.in_([JobStatus.queued.value, JobStatus.running.value])).count()
        finally:
            db.close()
        if not pending:
            break
        time.sleep(0.2)
    return n


_stop = threading.Event()


def worker_loop(worker_id: str | None = None, stop: threading.Event | None = None) -> None:
    s = get_settings()
    stop = stop or _stop
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{threading.get_ident() % 10000}"
    log.info("worker %s started (poll=%.1fs, lease=%ss)", worker_id, s.worker_poll_seconds, s.job_lease_seconds)
    while not stop.is_set():
        try:
            if not run_once(worker_id):
                stop.wait(s.worker_poll_seconds)
        except Exception:  # never let the loop die
            log.exception("worker loop error")
            stop.wait(s.worker_poll_seconds * 3)
    log.info("worker %s stopped", worker_id)


def main() -> None:
    from ..logging_setup import configure_logging
    from ..migrate import upgrade_db

    configure_logging()
    upgrade_db()
    s = get_settings()

    def _sig(*_):
        _stop.set()

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)
    threads = [threading.Thread(target=worker_loop, daemon=True) for _ in range(max(1, s.worker_concurrency))]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        time.sleep(0.5)
