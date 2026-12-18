"""Upload intake: validation, exact-byte deduplication and atomic document+job creation.

The upload request returns as soon as the bytes are stored and the job row is committed; no extraction
or indexing happens on the request path."""
from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    Client,
    DocStatus,
    Document,
    JobEvent,
    JobStage,
    JobStatus,
    ProcessingJob,
    utcnow,
)
from .audit import audit
from .cache import invalidate_client_cache
from .storage import get_storage

SUPPORTED = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
}
FAULTS = {"extract_transient_once", "index_transient_once", "index_transient_always", "extract_permanent"}


class UploadRejected(Exception):
    def __init__(self, code: str, message: str, http_status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def sniff_mime(data: bytes) -> str | None:
    """Decide the type from magic bytes, never from the filename or the client's Content-Type."""
    head = data[:16]
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def safe_filename(name: str) -> str:
    name = (name or "upload").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*').strip()
    return name[:200] or "upload"


@dataclass
class IntakeResult:
    document: Document
    duplicate: bool


def intake(
    db: Session,
    *,
    client: Client,
    user_id: str,
    filename: str,
    data: bytes,
    fault: str | None = None,
) -> IntakeResult:
    s = get_settings()
    filename = safe_filename(filename)
    if not data:
        raise UploadRejected("empty_file", "The file is empty.")
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise UploadRejected("file_too_large", f"File exceeds the {s.max_upload_mb} MB limit.", 413)
    mime = sniff_mime(data)
    if mime is None:
        raise UploadRejected(
            "unsupported_type", "Unsupported file type. Accepted: PDF, PNG, JPEG (detected from file content).", 415
        )
    if fault is not None and fault not in FAULTS:
        raise UploadRejected("invalid_fault", f"Unknown fault injection '{fault}'.")

    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Document).where(Document.client_id == client.id, Document.sha256 == sha))
    if existing:
        # Same bytes in the same workspace → the same document. No new record, job or index entry.
        audit(db, "document.duplicate_upload", firm_id=client.firm_id, client_id=client.id, user_id=user_id,
              target_type="document", target_id=existing.id, filename=filename)
        db.commit()
        return IntakeResult(existing, True)

    if mime == "application/pdf":
        n_pdfs = db.scalar(
            select(func.count()).where(Document.client_id == client.id, Document.mime_type == "application/pdf")
        )
        if n_pdfs >= s.max_pdfs_per_client:
            raise UploadRejected(
                "workspace_pdf_limit", f"This client workspace already holds the maximum of {s.max_pdfs_per_client} PDFs.", 409
            )

    storage = get_storage()
    key = storage.original_key(client.firm_id, client.id, sha, SUPPORTED[mime])
    storage.put(key, data)

    doc = Document(
        firm_id=client.firm_id,
        client_id=client.id,
        filename=filename,
        mime_type=mime,
        size_bytes=len(data),
        sha256=sha,
        storage_path=key,
        status=DocStatus.queued.value,
        uploaded_by=user_id,
    )
    db.add(doc)
    try:
        db.flush()
    except IntegrityError:
        # Concurrent upload of the same bytes won the unique constraint race.
        db.rollback()
        existing = db.scalar(select(Document).where(Document.client_id == client.id, Document.sha256 == sha))
        return IntakeResult(existing, True)
    job = ProcessingJob(
        document_id=doc.id,
        firm_id=client.firm_id,
        client_id=client.id,
        stage=JobStage.extract.value,
        status=JobStatus.queued.value,
        max_attempts=s.job_max_attempts,
        fault_injection=fault,
    )
    db.add(job)
    db.flush()
    db.add(JobEvent(job_id=job.id, document_id=doc.id, stage=job.stage, event="queued", attempt=0,
                    message="fault injection: " + fault if fault else None))
    audit(db, "document.uploaded", firm_id=client.firm_id, client_id=client.id, user_id=user_id,
          target_type="document", target_id=doc.id, filename=filename, size=len(data), mime=mime)
    db.commit()
    return IntakeResult(doc, False)


def retry_document(db: Session, doc: Document, user_id: str, clear_fault: bool = True) -> ProcessingJob:
    """Re-queue a FAILED document at the stage that failed. Previously written output for that stage is
    replaced atomically by the worker, so a retry can never duplicate rows."""
    job = doc.job
    if doc.status != DocStatus.failed.value or job is None:
        raise UploadRejected("not_failed", "Only FAILED documents can be retried.", 409)
    job.status = JobStatus.queued.value
    job.attempts = 0
    job.run_after = utcnow()
    job.lease_owner = None
    job.lease_expires_at = None
    job.finished_at = None
    if clear_fault:
        job.fault_injection = None
    doc.status = DocStatus.queued.value
    doc.failed_stage = None
    doc.error_code = None
    doc.error_message = None
    db.add(JobEvent(job_id=job.id, document_id=doc.id, stage=job.stage, event="manual_retry", attempt=0))
    audit(db, "document.retry", firm_id=doc.firm_id, client_id=doc.client_id, user_id=user_id,
          target_type="document", target_id=doc.id, stage=job.stage)
    db.commit()
    return job


def delete_document(db: Session, doc: Document, user_id: str) -> None:
    was_ready = doc.status == DocStatus.ready.value
    client = db.get(Client, doc.client_id)
    key = doc.storage_path
    doc_id = doc.id
    db.delete(doc)
    if was_ready:
        client.index_version += 1
    audit(db, "document.deleted", firm_id=client.firm_id, client_id=client.id, user_id=user_id,
          target_type="document", target_id=doc_id)
    db.commit()
    invalidate_client_cache(db, client.firm_id, client.id)
    get_storage().delete(key)
    shutil.rmtree(get_settings().pages_dir / doc_id, ignore_errors=True)
