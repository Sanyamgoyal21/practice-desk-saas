"""Uploads, processing status, library, extraction viewer data, page images, originals, retry, export."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import AuthContext, get_auth, get_client_or_404, get_document_or_404
from ..models import (
    Document,
    DocumentPage,
    DocumentParty,
    ExtractedField,
    ExtractedLineItem,
    ExtractedTable,
    ExtractionWarning,
    JobEvent,
    ProcessingJob,
)
from ..schemas import (
    DocumentOut,
    DocumentStatusOut,
    ExtractionOut,
    FieldOut,
    JobOut,
    LineItemOut,
    PageOut,
    PartyOut,
    Provenance,
    TableOut,
    UploadResponse,
    UploadResult,
    WarningOut,
)
from ..services.audit import audit
from ..services.documents import FAULTS, UploadRejected, delete_document, intake, retry_document
from ..services.storage import get_storage

router = APIRouter(tags=["documents"])


# ------------------------------------------------------------------ upload / list
@router.post("/clients/{client_id}/documents", response_model=UploadResponse, status_code=202)
async def upload_documents(
    client_id: str,
    files: list[UploadFile] = File(...),
    simulate: str | None = Form(default=None),
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    s = get_settings()
    client = get_client_or_404(db, ctx, client_id)
    if not ctx.is_staff:
        raise HTTPException(403, "Client users cannot upload documents")
    if len(files) > s.max_files_per_batch:
        raise HTTPException(413, f"At most {s.max_files_per_batch} files per upload")
    fault = None
    if simulate:
        if not s.enable_fault_injection or not ctx.is_admin:
            raise HTTPException(403, "Fault simulation is disabled or requires an admin")
        if simulate not in FAULTS:
            raise HTTPException(422, f"Unknown simulation; choose one of {sorted(FAULTS)}")
        fault = simulate
    results = []
    limit = s.max_upload_mb * 1024 * 1024
    for f in files:
        data = await f.read(limit + 1)
        try:
            res = intake(db, client=client, user_id=ctx.user.id, filename=f.filename or "upload", data=data, fault=fault)
            doc = res.document
            results.append(UploadResult(filename=doc.filename, accepted=True, duplicate=res.duplicate, document_id=doc.id,
                                        job_id=doc.job.id if doc.job else None, status=doc.status))
        except UploadRejected as e:
            results.append(UploadResult(filename=f.filename or "upload", accepted=False, error_code=e.code, error=e.message))
    return UploadResponse(results=results)


@router.get("/clients/{client_id}/documents", response_model=list[DocumentOut])
def list_documents(client_id: str, status: str | None = None, q: str | None = None,
                   ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    stmt = select(Document).where(Document.firm_id == ctx.firm.id, Document.client_id == client.id)
    if status:
        stmt = stmt.where(Document.status == status.upper())
    if q:
        stmt = stmt.where(Document.filename.ilike(f"%{q}%"))
    return list(db.scalars(stmt.order_by(Document.created_at.desc())))


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return get_document_or_404(db, ctx, document_id)


@router.get("/documents/{document_id}/status", response_model=DocumentStatusOut)
def document_status(document_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == doc.id))
    events = []
    if job:
        for e in db.scalars(select(JobEvent).where(JobEvent.job_id == job.id).order_by(JobEvent.id)):
            events.append({"stage": e.stage, "event": e.event, "attempt": e.attempt, "message": e.message,
                           "created_at": e.created_at.isoformat()})
    return DocumentStatusOut(document_id=doc.id, status=doc.status, failed_stage=doc.failed_stage, error_code=doc.error_code,
                             error_message=doc.error_message, job=JobOut.model_validate(job) if job else None, events=events)


@router.post("/documents/{document_id}/retry", response_model=DocumentStatusOut)
def retry(document_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    if not ctx.is_staff:
        raise HTTPException(403, "Client users cannot retry processing")
    try:
        retry_document(db, doc, ctx.user.id)
    except UploadRejected as e:
        raise HTTPException(e.http_status, e.message)
    return document_status(document_id, ctx, db)


@router.delete("/documents/{document_id}", status_code=204)
def remove(document_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    if not ctx.is_admin:
        raise HTTPException(403, "Firm owner or admin role required")
    delete_document(db, doc, ctx.user.id)
    return Response(status_code=204)


# ------------------------------------------------------------------ extraction
def _prov(doc_id: str, page, bbox, anchor, method, conf) -> Provenance:
    return Provenance(document_id=doc_id, page=page, bbox=bbox, anchor_text=anchor, method=method, confidence=conf)


def build_extraction(db: Session, doc: Document, token: str | None = None) -> ExtractionOut:
    pages = list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_number)))
    fields = list(db.scalars(select(ExtractedField).where(ExtractedField.document_id == doc.id)))
    items = list(db.scalars(select(ExtractedLineItem).where(ExtractedLineItem.document_id == doc.id).order_by(ExtractedLineItem.row_index)))
    parties = list(db.scalars(select(DocumentParty).where(DocumentParty.document_id == doc.id)))
    tables = list(db.scalars(select(ExtractedTable).where(ExtractedTable.document_id == doc.id)
                             .order_by(ExtractedTable.page_number, ExtractedTable.table_index)))
    warnings = list(db.scalars(select(ExtractionWarning).where(ExtractionWarning.document_id == doc.id)
                               .order_by(ExtractionWarning.page_number)))
    recon = next((json.loads(f.value) for f in fields if f.group == "reconciliation" and f.name == "summary" and f.value), {})
    q = f"?access_token={token}" if token else ""
    return ExtractionOut(
        document=DocumentOut.model_validate(doc),
        pages=[PageOut(page=p.page_number, width=p.width, height=p.height, method=p.method, rotation_applied=p.rotation_applied,
                       ocr_confidence=p.ocr_confidence, text=p.text, layout=p.layout,
                       image_url=f"/api/documents/{doc.id}/pages/{p.page_number}/image{q}" if p.image_path else None)
               for p in pages],
        fields=[FieldOut(name=f.name, group=f.group, value=f.value, numeric_value=f.numeric_value,
                         source=_prov(doc.id, f.page_number, f.bbox, f.anchor_text, f.method, f.confidence))
                for f in fields if f.group != "reconciliation"],
        line_items=[LineItemOut(row_index=i.row_index, sku=i.sku, description=i.description, hsn=i.hsn, quantity=i.quantity,
                                uom=i.uom, unit_price=i.unit_price, tax_rate=i.tax_rate, amount=i.amount, raw_cells=i.raw_cells,
                                source=_prov(doc.id, i.page_number, i.bbox, None, i.method, i.confidence)) for i in items],
        parties=[PartyOut(role=p.role, name=p.name, gstin=p.gstin,
                          source=_prov(doc.id, p.page_number, p.bbox, p.anchor_text, p.method, p.confidence)) for p in parties],
        tables=[TableOut(page=t.page_number, table_index=t.table_index, bbox=t.bbox, header=t.header, rows=t.rows) for t in tables],
        warnings=[WarningOut(code=w.code, severity=w.severity, message=w.message, page=w.page_number, bbox=w.bbox,
                             anchor_text=w.anchor_text, confidence=w.confidence) for w in warnings],
        reconciliation=recon,
    )


@router.get("/documents/{document_id}/extraction", response_model=ExtractionOut)
def get_extraction(document_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    return build_extraction(db, doc)


def _export_dict(db: Session, doc: Document) -> dict:
    ex = build_extraction(db, doc).model_dump(mode="json")
    for p in ex["pages"]:
        p.pop("image_url", None)
        p.pop("layout", None)
    return {"schema": "practice-desk.extraction/v1", "extraction_version": doc.extraction_version, **ex}


@router.get("/documents/{document_id}/export")
def export_document(document_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    body = json.dumps(_export_dict(db, doc), indent=2, ensure_ascii=False)
    audit(db, "document.exported", firm_id=doc.firm_id, client_id=doc.client_id, user_id=ctx.user.id,
          target_type="document", target_id=doc.id)
    db.commit()
    name = Path(doc.filename).stem + ".extraction.json"
    return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/clients/{client_id}/export")
def export_client(client_id: str, format: str = Query("json", pattern="^(json|csv)$"),
                  ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    docs = list(db.scalars(select(Document).where(Document.client_id == client.id, Document.status == "READY")
                           .order_by(Document.filename)))
    audit(db, "client.exported", firm_id=client.firm_id, client_id=client.id, user_id=ctx.user.id, format=format)
    db.commit()
    if format == "json":
        body = json.dumps({"schema": "practice-desk.client-export/v1", "client": client.name,
                           "documents": [_export_dict(db, d) for d in docs]}, indent=2, ensure_ascii=False)
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="client-extractions.json"'})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["document_id", "filename", "doc_type", "row_index", "page", "description", "quantity", "unit_price", "amount",
                "vendor", "invoice_number", "invoice_date", "currency", "displayed_total"])
    for d in docs:
        f = {x.name: x.value for x in db.scalars(select(ExtractedField).where(ExtractedField.document_id == d.id))}
        for it in db.scalars(select(ExtractedLineItem).where(ExtractedLineItem.document_id == d.id).order_by(ExtractedLineItem.row_index)):
            w.writerow([d.id, d.filename, d.doc_type, it.row_index, it.page_number, it.description, it.quantity, it.unit_price,
                        it.amount, f.get("vendor"), f.get("invoice_number") or f.get("credit_note_number"), f.get("invoice_date"),
                        f.get("currency"), f.get("total")])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="client-line-items.csv"'})


# ------------------------------------------------------------------ files
@router.get("/documents/{document_id}/pages/{page}/image")
def page_image(document_id: str, page: int, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    p = db.scalar(select(DocumentPage).where(DocumentPage.document_id == doc.id, DocumentPage.page_number == page))
    # The file location is derived from this server's DATA_DIR, never from the stored absolute path, so renders
    # stay reachable after a move to another host or data volume (and no path from the DB is ever served).
    base = get_settings().pages_dir / doc.id
    if p is None or not p.image_path:
        raise HTTPException(404, "Page image not available")
    path = _webp_page(base / f"{page}.webp", base / f"{page}.png")
    if path is None:
        raise HTTPException(404, "Page image not available")
    media = "image/webp" if path.suffix == ".webp" else "image/png"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


def _webp_page(webp: Path, legacy_png: Path) -> Path | None:
    """Page renders are stored as WebP. Pages rendered before that change are PNG: convert one once, on first view."""
    if webp.is_file():
        return webp
    if not legacy_png.is_file():
        return None
    try:
        import cv2

        from ..pipeline.reader import VIEW_WEBP_QUALITY

        img = cv2.imread(str(legacy_png), cv2.IMREAD_COLOR)
        tmp = webp.with_suffix(".tmp.webp")
        if img is not None and cv2.imwrite(str(tmp), img, [cv2.IMWRITE_WEBP_QUALITY, VIEW_WEBP_QUALITY]):
            tmp.replace(webp)
            legacy_png.unlink(missing_ok=True)
            return webp
    except Exception:  # noqa: BLE001 - a failed conversion still serves the original render
        pass
    return legacy_png


@router.get("/documents/{document_id}/original")
def original(document_id: str, download: bool = False, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    doc = get_document_or_404(db, ctx, document_id)
    path = get_storage().path(doc.storage_path)
    if not path.exists():
        raise HTTPException(404, "Original file missing")
    disp = "attachment" if download else "inline"
    safe = doc.filename.replace('"', "")
    return FileResponse(path, media_type=doc.mime_type, headers={
        "Content-Disposition": f'{disp}; filename="{safe}"', "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox", "Cache-Control": "private, max-age=3600"})
