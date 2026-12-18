"""The two processing stages executed by the worker.

extract  – read file → per-page native text / OCR → layout → structured data → chunk drafts.
           All derived rows for the document are replaced in ONE transaction (delete + insert), so a
           retry after a crash or a transient error can never leave duplicates or half-written output.
index    – embed chunk drafts (in committed batches, so long documents make progress), then publish:
           document READY + client.index_version + 1 in ONE transaction. Until that commit the
           document's chunks are invisible to search (search only reads READY documents).
"""
from __future__ import annotations

import json
import logging
import time

import numpy as np
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..models import (
    Client,
    DocStatus,
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentParty,
    ExtractedField,
    ExtractedLineItem,
    ExtractedTable,
    ExtractionWarning,
    ProcessingJob,
    utcnow,
)
from ..retrieval.embeddings import get_embedder
from ..services.cache import invalidate_client_cache
from ..services.storage import get_storage
from .chunking import build_chunks
from .layout import analyse_page
from .ocr import get_ocr_provider
from .reader import read_document
from .structure import extract_structured
from .types import ExtractionError, TransientError

log = logging.getLogger("practice_desk.stages")
EXTRACTION_VERSION = "x6"
DERIVED = [DocumentChunk, DocumentPage, ExtractedField, ExtractedLineItem, ExtractedTable, ExtractionWarning, DocumentParty]


def _clear_derived(db: Session, document_id: str) -> None:
    for model in DERIVED:
        db.execute(delete(model).where(model.document_id == document_id))


def run_extract(db: Session, doc: Document, job: ProcessingJob) -> dict:
    t0 = time.time()
    if job.fault_injection == "extract_permanent":
        raise ExtractionError("simulated_permanent_failure", "Simulated permanent extraction failure (fault injection).")
    try:
        data = get_storage().read(doc.storage_path)
    except FileNotFoundError:
        raise ExtractionError("original_missing", "The stored original file is missing.")
    pages = read_document(data, doc.mime_type, doc.id, get_ocr_provider())
    for pm in pages:
        analyse_page(pm)
    st = extract_structured(pages)
    chunks = build_chunks(pages, st, doc.filename)

    _clear_derived(db, doc.id)
    for pm in pages:
        db.add(DocumentPage(
            document_id=doc.id, page_number=pm.page_number, width=pm.width, height=pm.height, method=pm.method,
            rotation_applied=pm.rotation_applied, ocr_confidence=pm.ocr_confidence, text=pm.text,
            layout={"blocks": pm.blocks, "skew_corrected": pm.skew_corrected}, image_path=pm.image_path,
        ))
    for f in st.fields:
        db.add(ExtractedField(document_id=doc.id, group=f.group, name=f.name, value=f.value, numeric_value=f.numeric_value,
                              page_number=f.page, bbox=f.bbox, anchor_text=f.anchor, method=f.method, confidence=f.confidence))
    db.add(ExtractedField(document_id=doc.id, group="reconciliation", name="summary",
                          value=json.dumps(st.reconciliation, default=float), method="derived"))
    for it in st.items:
        db.add(ExtractedLineItem(document_id=doc.id, row_index=it.row_index, page_number=it.page, bbox=it.bbox, sku=it.sku,
                                 description=it.description, hsn=it.hsn, quantity=it.quantity, uom=it.uom,
                                 unit_price=it.unit_price, tax_rate=it.tax_rate, amount=it.amount, raw_cells=it.raw_cells,
                                 method=it.method, confidence=it.confidence))
    for t in st.tables:
        db.add(ExtractedTable(document_id=doc.id, page_number=t["page"], table_index=t["table_index"], bbox=t["bbox"],
                              header=t["header"], rows=t["rows"]))
    for w in st.warnings:
        db.add(ExtractionWarning(document_id=doc.id, page_number=w.page, code=w.code, severity=w.severity, message=w.message,
                                 bbox=w.bbox, anchor_text=w.anchor, confidence=w.confidence))
    for p in st.parties:
        db.add(DocumentParty(document_id=doc.id, client_id=doc.client_id, role=p.role, name=p.name, gstin=p.gstin,
                             page_number=p.page, bbox=p.bbox, anchor_text=p.anchor, method=p.method, confidence=p.confidence))
    for i, c in enumerate(chunks):
        db.add(DocumentChunk(firm_id=doc.firm_id, client_id=doc.client_id, document_id=doc.id, chunk_index=i,
                             chunk_type=c.chunk_type, page_number=c.page, section_path=c.section_path, text=c.text,
                             search_text=c.search_text, context_text=c.context_text, bbox=c.bbox, line_refs=c.line_refs))
    ocr_pages = [p for p in pages if p.method != "native"]
    confs = [p.ocr_confidence for p in ocr_pages if p.ocr_confidence is not None]
    doc.page_count = len(pages)
    doc.doc_type = st.doc_type
    doc.ocr_pages = len(ocr_pages)
    doc.mean_ocr_confidence = round(float(np.mean(confs)), 4) if confs else None
    doc.warning_count = sum(1 for w in st.warnings if w.severity != "info")
    doc.extraction_version = EXTRACTION_VERSION
    db.flush()

    if job.fault_injection == "extract_transient_once" and job.attempts <= 1:
        # Output has been written in this transaction; the error rolls it back, and the retry rewrites it.
        raise TransientError("Simulated transient failure after extraction output was written (fault injection).")
    return {"pages": len(pages), "ocr_pages": len(ocr_pages), "chunks": len(chunks), "items": len(st.items),
            "warnings": len(st.warnings), "seconds": round(time.time() - t0, 2)}


def run_index(db: Session, doc: Document, job: ProcessingJob) -> dict:
    t0 = time.time()
    embedder = get_embedder()
    chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)))
    batch = 32
    for start in range(0, len(chunks), batch):
        group = chunks[start:start + batch]
        try:
            vecs = embedder.embed([c.search_text or c.text for c in group])
        except TransientError:
            raise
        except Exception as e:
            raise TransientError(f"Embedding provider failed: {e}") from e
        for c, v in zip(group, vecs):
            c.embedding = np.asarray(v, dtype=np.float32).tobytes()
            c.embedding_model = embedder.tag
        db.commit()  # progress is durable; rows are UPDATEd in place, so a retry overwrites, never duplicates
        if job.fault_injection in ("index_transient_once", "index_transient_always") and (
            job.fault_injection == "index_transient_always" or job.attempts <= 1
        ):
            raise TransientError("Simulated transient indexing failure after a batch was already written (fault injection).")

    # Atomic publish.
    doc.status = DocStatus.ready.value
    doc.ready_at = utcnow()
    doc.failed_stage = None
    doc.error_code = None
    doc.error_message = None
    db.execute(update(Client).where(Client.id == doc.client_id).values(index_version=Client.index_version + 1))
    return {"chunks_embedded": len(chunks), "embedding_model": embedder.tag, "seconds": round(time.time() - t0, 2)}


def after_publish(db: Session, doc: Document) -> None:
    invalidate_client_cache(db, doc.firm_id, doc.client_id)
