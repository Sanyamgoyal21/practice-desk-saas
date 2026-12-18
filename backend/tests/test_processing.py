"""Tests 1-3 (extraction), 6 (duplicate upload), 7 (corrupted PDF), 8 (retry) and upload validation.

Every document here goes through the real upload API, the durable job queue and the real worker."""
from __future__ import annotations

from sqlalchemy import func, select

from conftest import FIXTURES, Firm, process_all

OCR = FIXTURES / "04_OCR_And_Recovery"
TEXT_INVOICE = OCR / "01_text_invoice.pdf"
SCANNED_PNG = OCR / "03_scanned_invoice.png"
CORRUPTED = OCR / "corrupted_invoice_expected_failure.pdf"
TIMBER = FIXTURES / "01_Juniper_Transit" / "02_timber_handwritten_scan.pdf"
STEEL = FIXTURES / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf"


def _doc(api, f: Firm, cid: str, name: str) -> dict:
    return next(d for d in f.documents(cid) if d["filename"] == name)


def _extraction(api, f: Firm, doc_id: str) -> dict:
    r = api.get(f"/api/documents/{doc_id}/extraction", headers=f.owner)
    assert r.status_code == 200, r.text
    return r.json()


def _fields(ex: dict) -> dict:
    return {x["name"]: x for x in ex["fields"]}


def _counts(document_id: str) -> dict:
    from app.db import SessionLocal
    from app.models import DocumentChunk, DocumentPage, DocumentParty, ExtractedField, ExtractedLineItem, ExtractionWarning

    db = SessionLocal()
    try:
        return {m.__tablename__: db.scalar(select(func.count()).select_from(m).where(m.document_id == document_id))
                for m in (DocumentChunk, DocumentPage, DocumentParty, ExtractedField, ExtractedLineItem, ExtractionWarning)}
    finally:
        db.close()


# ---------------------------------------------------------------- Test 1
def test_01_selectable_text_invoice(processed, api):
    f, clients = processed
    doc = _doc(api, f, clients["04"], "01_text_invoice.pdf")
    assert doc["status"] == "READY" and doc["ocr_pages"] == 0
    ex = _extraction(api, f, doc["id"])
    fl = _fields(ex)
    assert fl["vendor"]["value"] == "Northbay Supplies"
    assert fl["invoice_number"]["value"] == "JT-2026-014"
    assert fl["invoice_date"]["value"] == "2026-12-02"
    assert fl["currency"]["value"] == "INR"
    assert fl["displayed_total"]["numeric_value"] == 11890.0
    items = ex["line_items"]
    assert [(i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in items] == [
        ("Dock labels", 3, 1240.0, 3720.0), ("Cable trays", 7, 850.0, 5950.0), ("Safety tags", 6, 320.0, 1920.0)]
    # Provenance: every value carries document id, page and a bounding box / anchor.
    for v in [fl["vendor"], fl["invoice_number"], fl["invoice_date"], fl["displayed_total"], *items]:
        src = v["source"]
        assert src["document_id"] == doc["id"] and src["page"] == 1 and src["bbox"] and len(src["bbox"]) == 4
    assert ex["reconciliation"]["status"] == "match"
    # JSON export is available and self-describing.
    r = api.get(f"/api/documents/{doc['id']}/export", headers=f.owner)
    assert r.status_code == 200 and r.json()["schema"] == "practice-desk.extraction/v1"


def test_01b_multi_page_native_invoice_reconciles(processed, api):
    f, clients = processed
    doc = _doc(api, f, clients["01_Juniper_Transit"], "01_steel_tax_invoice.pdf")
    ex = _extraction(api, f, doc["id"])
    assert len(ex["line_items"]) == 30
    assert {i["source"]["page"] for i in ex["line_items"]} == {1, 2}
    assert ex["reconciliation"]["status"] == "match"
    roles = {(p["role"], p["name"], p["gstin"]) for p in ex["parties"]}
    assert ("seller", "Northforge Steelworks", "05DEMOX0441J1ZX") in roles
    assert any(r == "bill_to" and n == "Juniper Transit" for r, n, _ in roles)


# ---------------------------------------------------------------- Test 2
def test_02_scanned_invoice(processed, api):
    f, clients = processed
    doc = _doc(api, f, clients["04"], "03_scanned_invoice.png")
    assert doc["status"] == "READY" and doc["ocr_pages"] == 1 and doc["mean_ocr_confidence"] is not None
    ex = _extraction(api, f, doc["id"])
    page = ex["pages"][0]
    assert page["method"] == "ocr" and page["ocr_confidence"] > 0.5 and page["image_url"]
    assert "QP-2026-031" in page["text"]
    fl = _fields(ex)
    assert fl["invoice_number"]["value"] == "QP-2026-031"
    assert fl["invoice_number"]["source"]["method"] == "ocr" and fl["invoice_number"]["source"]["confidence"] is not None
    # Rows sum to 3,240 but the printed total is 3,250: reported, never corrected.
    assert fl["displayed_total"]["numeric_value"] == 3250.0
    assert ex["reconciliation"]["status"] == "mismatch"
    codes = {w["code"] for w in ex["warnings"]}
    assert "total_mismatch" in codes and "handwritten_note" in codes
    # The page image renders for the viewer.
    r = api.get(page["image_url"], headers=f.owner)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"


# ---------------------------------------------------------------- Test 3
def test_03_handwritten_timber_invoice(processed, api):
    f, clients = processed
    doc = _doc(api, f, clients["01_Juniper_Transit"], "02_timber_handwritten_scan.pdf")
    ex = _extraction(api, f, doc["id"])
    fl = _fields(ex)
    assert fl["invoice_number"]["value"] == "CT-205"
    assert len(ex["line_items"]) == 24
    notes = [w for w in ex["warnings"] if w["code"] == "handwritten_note"]
    assert any("recheck freight" in (w["anchor_text"] or w["message"]).lower() for w in notes)  # legible handwriting read
    # Ambiguous / low-confidence values are preserved as warnings with location, not silently "fixed".
    review = [w for w in ex["warnings"] if w["code"] in ("low_confidence_text", "ambiguous_value", "illegible_mark", "ambiguous_handwriting")]
    assert review and all(w["page"] for w in review)
    # The intentional discrepancy: 232,036 + 41,766.48 = 273,802.48 vs printed 273,877.48.
    chk = next(c for c in ex["reconciliation"]["checks"] if c["check"] == "computed_vs_displayed_total")
    assert not chk["ok"] and round(chk["difference"], 2) == 75.0
    assert fl["displayed_total"]["numeric_value"] == 273877.48  # displayed value kept as printed
    assert any(w["code"] == "total_mismatch" for w in ex["warnings"])


# ---------------------------------------------------------------- Test 6
def test_06_duplicate_upload(api):
    f = Firm(api)
    cid = f.client()
    first = f.upload(cid, TEXT_INVOICE)[0]
    second = f.upload(cid, TEXT_INVOICE)[0]
    same_batch = f.upload(cid, raw=[("copy-a.pdf", TEXT_INVOICE.read_bytes()), ("copy-b.pdf", TEXT_INVOICE.read_bytes())])
    assert first["accepted"] and not first["duplicate"]
    assert second["duplicate"] and second["document_id"] == first["document_id"]
    assert all(r["duplicate"] and r["document_id"] == first["document_id"] for r in same_batch)
    process_all()
    docs = f.documents(cid)
    assert len(docs) == 1 and docs[0]["status"] == "READY"
    before = _counts(first["document_id"])
    # Uploading again after READY creates no job and no new searchable rows.
    assert f.upload(cid, TEXT_INVOICE)[0]["duplicate"]
    process_all()
    assert _counts(first["document_id"]) == before
    r = api.post(f"/api/clients/{cid}/search", json={"query": "Dock labels"}, headers=f.owner).json()
    assert len({h["document_id"] for h in r["hits"]}) == 1


# ---------------------------------------------------------------- Test 7
def test_07_corrupted_pdf(api):
    f = Firm(api)
    cid = f.client()
    res = f.upload(cid, CORRUPTED, TEXT_INVOICE)
    assert all(r["accepted"] for r in res)  # it *looks* like a PDF (magic bytes) → accepted, fails in the worker
    process_all()
    bad = _doc(api, f, cid, CORRUPTED.name)
    good = _doc(api, f, cid, TEXT_INVOICE.name)
    assert bad["status"] == "FAILED" and bad["failed_stage"] == "extraction"
    assert bad["error_code"] == "unreadable_pdf" and "pdf" in bad["error_message"].lower()
    assert good["status"] == "READY"  # other jobs continue normally
    st = api.get(f"/api/documents/{bad['id']}/status", headers=f.owner).json()
    assert st["job"]["status"] == "failed" and any(e["event"] == "failed" for e in st["events"])
    assert st["job"]["attempts"] == 1  # permanent error: not retried pointlessly
    # A failed document is never searchable.
    ans = f.ask(cid, "What is the total amount due?")
    assert all(c["document_id"] != bad["id"] for c in ans["message"]["citations"])


# ---------------------------------------------------------------- Test 8
def test_08_transient_failure_auto_retry_no_duplicates(api):
    f = Firm(api)
    clean_c, faulty_c = f.client(), f.client()
    clean = f.upload(clean_c, TEXT_INVOICE)[0]["document_id"]
    faulty = f.upload(faulty_c, TEXT_INVOICE, simulate="extract_transient_once")[0]["document_id"]
    process_all()
    st = api.get(f"/api/documents/{faulty}/status", headers=f.owner).json()
    assert st["status"] == "READY" and st["job"]["attempts"] == 2
    assert any(e["event"] == "retry_scheduled" for e in st["events"])
    assert _counts(faulty) == _counts(clean)  # identical output, nothing duplicated


def test_08b_failed_indexing_then_manual_retry(api):
    f = Firm(api)
    clean_c, cid = f.client(), f.client()
    clean = f.upload(clean_c, TEXT_INVOICE)[0]["document_id"]
    doc = f.upload(cid, TEXT_INVOICE, simulate="index_transient_always")[0]["document_id"]
    process_all()
    d = api.get(f"/api/documents/{doc}", headers=f.owner).json()
    assert d["status"] == "FAILED" and d["failed_stage"] == "indexing" and d["error_code"] == "retries_exhausted"
    # Not searchable while FAILED, even though some chunk embeddings were already written.
    assert api.post(f"/api/clients/{cid}/search", json={"query": "Dock labels"}, headers=f.owner).json()["hits"] == []
    # Retry is safe: re-runs the failed step, ends READY with exactly the same rows as a clean run.
    r = api.post(f"/api/documents/{doc}/retry", headers=f.owner)
    assert r.status_code == 200 and r.json()["status"] == "QUEUED"
    process_all()
    assert api.get(f"/api/documents/{doc}", headers=f.owner).json()["status"] == "READY"
    assert _counts(doc) == _counts(clean)
    hits = api.post(f"/api/clients/{cid}/search", json={"query": "Dock labels"}, headers=f.owner).json()["hits"]
    assert hits and len({h["chunk_id"] for h in hits}) == len(hits)
    # Retrying a READY document is refused.
    assert api.post(f"/api/documents/{doc}/retry", headers=f.owner).status_code == 409


def test_08c_permanent_extraction_failure_is_reported(api):
    f = Firm(api)
    cid = f.client()
    doc = f.upload(cid, TEXT_INVOICE, simulate="extract_permanent")[0]["document_id"]
    process_all()
    d = api.get(f"/api/documents/{doc}", headers=f.owner).json()
    assert d["status"] == "FAILED" and d["failed_stage"] == "extraction" and d["error_code"] == "simulated_permanent_failure"


def test_08d_fault_simulation_requires_admin(api):
    f = Firm(api)
    cid = f.client()
    acc = f.user("accountant", [cid])
    r = api.post(f"/api/clients/{cid}/documents", files=[("files", ("a.pdf", TEXT_INVOICE.read_bytes()))],
                 data={"simulate": "extract_transient_once"}, headers=acc)
    assert r.status_code == 403


# ---------------------------------------------------------------- upload validation
def test_upload_validation(api):
    from app.config import get_settings

    f = Firm(api)
    cid = f.client()
    res = f.upload(cid, raw=[("empty.pdf", b""), ("note.txt", b"hello world"), ("fake.pdf", b"MZ\x90\x00 not a pdf")])
    assert [r["error_code"] for r in res] == ["empty_file", "unsupported_type", "unsupported_type"]
    # Per-workspace PDF limit (lowered for the test; default 50).
    s = get_settings()
    old = s.max_pdfs_per_client
    s.max_pdfs_per_client = 1
    try:
        assert f.upload(cid, TEXT_INVOICE)[0]["accepted"]
        r = f.upload(cid, STEEL)[0]
        assert not r["accepted"] and r["error_code"] == "workspace_pdf_limit"
        assert f.upload(cid, SCANNED_PNG)[0]["accepted"]  # images do not count toward the PDF limit
    finally:
        s.max_pdfs_per_client = old


def test_legacy_png_page_render_is_converted_to_webp(processed, api):
    """Pages rendered before the WebP switch were saved as PNG; they still load, and are converted once."""
    import cv2

    from app.config import get_settings

    f, clients = processed
    doc = _doc(api, f, clients["04"], "03_scanned_invoice.png")
    base = get_settings().pages_dir / doc["id"]
    webp = base / "1.webp"
    png = base / "1.png"
    cv2.imwrite(str(png), cv2.imread(str(webp)))
    webp.unlink()
    r = api.get(f"/api/documents/{doc['id']}/pages/1/image", headers=f.owner)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert webp.is_file() and not png.exists()
