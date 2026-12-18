"""Tests 4 (long agreement), 5 (no answer), 11 (workspace-specific answers), 12 (background processing),
13 (repeat-query cache) and citation behaviour."""
from __future__ import annotations

from conftest import FIXTURES, Firm, process_all

NOT_FOUND = "Not found in the indexed documents."
OCR = FIXTURES / "04_OCR_And_Recovery"


# ---------------------------------------------------------------- Test 4
def test_04_long_agreement_clause_retrieval(processed, api):
    f, clients = processed
    cid = clients["03_Cedar_Fulfilment"]
    r = f.ask(cid, "What is the deadline to file a claim for delayed temperature-controlled shipments?")
    m = r["message"]
    assert m["meta"]["status"] in ("answered", "conflict")
    assert "14 calendar days" in m["content"]
    top = m["citations"][0]
    # Correct clause and page (Schedule C, p.13) — not the generic deadline from the opening pages.
    assert top["filename"] == "02_vendor_agreement_24_pages.pdf" and top["page"] == 13
    assert "13.2" in top["section_path"] and "Schedule C" in top["section_path"]
    assert "Schedule C" in top["context_text"] or "temperature" in top["context_text"].lower()  # surrounding context
    assert top["bbox"] and top["viewer_url"].startswith(f"/documents/{top['document_id']}?page=13")
    # The overridden general rule and the service notice are shown for comparison, with their own pages.
    pages = {(c["filename"], c["page"]) for c in m["citations"]}
    assert ("02_vendor_agreement_24_pages.pdf", 1) in pages
    assert any(c["filename"] == "01_cold_chain_service_notice.pdf" for c in m["citations"])
    assert "30 calendar days" in m["content"]
    # The cited original opens at that page.
    assert api.get(f"/api/documents/{top['document_id']}/original", headers=f.owner).status_code == 200


def test_04b_notice_does_not_amend_agreement(processed, api):
    f, clients = processed
    m = f.ask(clients["03_Cedar_Fulfilment"], "Does the service notice change the claim deadline?")["message"]
    assert m["citations"] and m["citations"][0]["filename"] == "01_cold_chain_service_notice.pdf"
    assert "does not change or state the filing deadline" in m["content"]


def test_04c_search_returns_clause_level_hits(processed, api):
    f, clients = processed
    r = api.post(f"/api/clients/{clients['03_Cedar_Fulfilment']}/search",
                 json={"query": "remedy request deadline temperature-controlled shipment"}, headers=f.owner).json()
    assert r["hits"][0]["page"] == 13 and "13.2" in r["hits"][0]["section_path"]
    assert len(r["hits"][0]["text"]) < 2000  # a clause, not the whole agreement


# ---------------------------------------------------------------- Test 5
def test_05_no_answer(processed, api):
    f, clients = processed
    for cid, q in [(clients["03_Cedar_Fulfilment"], "What is the CEO's favourite colour?"),
                   (clients["03_Cedar_Fulfilment"], "What interest rate applies to late payments?"),
                   (clients["01_Juniper_Transit"], "Who supplied the cement?"),
                   (clients["02_Meridian_Venue_Works"], "What is the PAN of Arcbeam Rolling Works?")]:
        m = f.ask(cid, q)["message"]
        assert m["meta"]["status"] == "not_found", (q, m["content"])
        assert m["content"].startswith(NOT_FOUND)
        assert not any(ch.isdigit() for ch in m["content"].replace(NOT_FOUND, "")), m["content"]  # nothing invented


# ---------------------------------------------------------------- Test 11
def test_11_workspace_specific_answers(processed, api):
    f, clients = processed
    q = "Who supplied the steel?"
    jun = f.ask(clients["01_Juniper_Transit"], q)["message"]
    mer = f.ask(clients["02_Meridian_Venue_Works"], q)["message"]
    assert "Northforge Steelworks" in jun["content"] and "05DEMOX0441J1ZX" in jun["content"]
    assert "Rivetlane" not in jun["content"]
    assert "Rivetlane Metals Distribution" in mer["content"] and "05DEMOX0071R1ZX" in mer["content"]
    assert "Northforge" not in mer["content"]
    jun_docs = {c["document_id"] for c in jun["citations"]}
    mer_docs = {c["document_id"] for c in mer["citations"]}
    assert jun_docs and mer_docs and not (jun_docs & mer_docs)
    # Seller vs manufacturer are kept apart; manufacturer GSTIN comes only from its registration record.
    m = f.ask(clients["02_Meridian_Venue_Works"], "Who manufactured the steel and what is the manufacturer's GSTIN?")["message"]
    assert "Arcbeam Rolling Works" in m["content"] and "05DEMOX0105A1ZX" in m["content"]
    assert any(c["filename"] == "03_manufacturer_registration_scan.pdf" for c in m["citations"])
    assert "05DEMOX0071R1ZX" not in m["content"].split("Arcbeam Rolling Works")[1].split("\n")[0]  # seller GSTIN not given to manufacturer


def test_11b_conversation_is_fresh_per_client(processed, api):
    f, clients = processed
    a = f.ask(clients["01_Juniper_Transit"], "Who supplied the timber?")
    b = f.ask(clients["02_Meridian_Venue_Works"], "Who supplied the timber?")
    assert a["conversation_id"] != b["conversation_id"]
    assert "Cedarline Timber Company" in a["message"]["content"]
    assert "Cedarline" not in b["message"]["content"]


# ---------------------------------------------------------------- Test 12
def test_12_background_processing(api):
    f = Firm(api)
    cid = f.client()
    f.upload(cid, OCR / "01_text_invoice.pdf")
    process_all()
    # A new upload is queued (not processed on the request path) …
    res = f.upload(cid, FIXTURES / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf")[0]
    assert res["status"] == "QUEUED"
    # … while the already-indexed document stays searchable.
    m = f.ask(cid, "Who is the supplier on the invoice for dock labels?")["message"]
    assert "Northbay Supplies" in m["content"]
    assert m["meta"]["pending_documents"] == 1 and "still processing" in m["meta"]["pending_note"]
    assert all(c["document_id"] != res["document_id"] for c in m["citations"])
    s = api.post(f"/api/clients/{cid}/search", json={"query": "Northforge Steelworks"}, headers=f.owner).json()
    assert all(h["document_id"] != res["document_id"] for h in s["hits"])
    # After the worker publishes it (READY), the new document is searchable on the very next query.
    process_all()
    assert api.get(f"/api/documents/{res['document_id']}", headers=f.owner).json()["status"] == "READY"
    m = f.ask(cid, "Who supplied the steel?")["message"]
    assert "Northforge Steelworks" in m["content"]
    assert m["meta"]["pending_documents"] == 0


# ---------------------------------------------------------------- Test 13
def test_13_repeat_query_cache_and_invalidation(api):
    f = Firm(api)
    cid = f.client()
    other = f.client()
    f.upload(cid, OCR / "01_text_invoice.pdf")
    f.upload(other, OCR / "01_text_invoice.pdf")
    process_all()
    q = "What is the total amount of the invoice?"
    first = f.ask(cid, q)["message"]
    second = f.ask(cid, "  what is the TOTAL amount of the invoice  ")["message"]  # normalised query → same key
    assert first["meta"]["cache"]["status"] == "miss" and first["meta"]["cache"]["stored"]
    assert second["meta"]["cache"]["status"] == "hit"
    assert second["content"] == first["content"]
    assert [c["quote"] for c in second["citations"]] == [c["quote"] for c in first["citations"]]
    # Same question in another client of the same firm never reuses this client's entry.
    assert f.ask(other, q)["message"]["meta"]["cache"]["status"] == "miss"
    # Index update → the cached answer is not reused; the new evidence appears.
    v0 = first["meta"]["cache"]["index_version"]
    f.upload(cid, FIXTURES / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf")
    process_all()
    third = f.ask(cid, q)["message"]
    assert third["meta"]["cache"]["status"] == "miss" and third["meta"]["cache"]["index_version"] > v0
    assert "01_steel_tax_invoice.pdf" in third["content"]
    # Deleting a document also invalidates.
    doc = next(d for d in f.documents(cid) if d["filename"] == "01_steel_tax_invoice.pdf")
    assert api.delete(f"/api/documents/{doc['id']}", headers=f.owner).status_code == 204
    fourth = f.ask(cid, q)["message"]
    assert fourth["meta"]["cache"]["status"] == "miss" and "01_steel_tax_invoice.pdf" not in fourth["content"]


def test_13b_search_cache_scoped_and_bounded(api):
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import RetrievalCache
    from sqlalchemy import func, select

    f = Firm(api)
    cid = f.client()
    f.upload(cid, OCR / "01_text_invoice.pdf")
    process_all()
    s = get_settings()
    old = s.cache_max_entries_per_client
    s.cache_max_entries_per_client = 3
    try:
        for i in range(6):
            api.post(f"/api/clients/{cid}/search", json={"query": f"dock labels {i}"}, headers=f.owner)
        db = SessionLocal()
        try:
            n = db.scalar(select(func.count()).select_from(RetrievalCache).where(RetrievalCache.client_id == cid))
        finally:
            db.close()
        assert n == 3  # size bound enforced per client (oldest evicted)
    finally:
        s.cache_max_entries_per_client = old
    r1 = api.post(f"/api/clients/{cid}/search", json={"query": "cable trays"}, headers=f.owner).json()
    r2 = api.post(f"/api/clients/{cid}/search", json={"query": "cable trays"}, headers=f.owner).json()
    assert r1["cache"]["status"] == "miss" and r2["cache"]["status"] == "hit" and r1["hits"] == r2["hits"]


def test_citation_endpoint_rechecks_access(processed, api):
    f, clients = processed
    m = f.ask(clients["01_Juniper_Transit"], "What is the total of the timber invoice?")["message"]
    assert "273,877.48" in m["content"] and "75.00" in m["content"]  # mismatch reported in the answer
    cit = m["citations"][0]
    assert api.get(f"/api/citations/{cit['id']}", headers=f.owner).status_code == 200
    other = Firm(api)
    assert api.get(f"/api/citations/{cit['id']}", headers=other.owner).status_code == 404


def test_14_summary_and_most_recent_invoice(processed, api):
    """'Summarise the most recent invoice' picks the invoice with the latest printed date (upload time breaks ties)
    and lists only extracted, cited facts. The expected document is worked out from the extraction API, not hardcoded."""
    f, clients = processed
    lab = clients["04"]
    docs = [d for d in f.documents(lab) if d["status"] == "READY" and d["doc_type"] == "invoice"]
    assert len(docs) >= 2

    def fields(doc_id):
        ex = api.get(f"/api/documents/{doc_id}/extraction", headers=f.owner).json()
        return {x["name"]: x["value"] for x in ex["fields"]}

    info = {d["id"]: (fields(d["id"]), d) for d in docs}
    newest = max(info, key=lambda k: ((info[k][0].get("invoice_date") or "")[:10] or info[k][1]["created_at"][:10], info[k][1]["created_at"]))
    nf, nd = info[newest]

    m = f.ask(lab, "Summarise the most recent invoice")["message"]
    assert m["meta"]["status"] == "answered" and m["meta"]["path"] == "summary"
    assert m["content"].startswith("Most recent")
    assert nd["filename"] in m["content"]
    for key in ("invoice_number", "displayed_total"):
        if nf.get(key):
            assert str(nf[key]) in m["content"]
    assert m["citations"] and all(c["document_id"] == newest for c in m["citations"])

    # The same selector works for a single field.
    t = f.ask(lab, "What is the total of the latest invoice?")["message"]
    assert t["meta"]["status"] == "answered" and nd["filename"] in t["content"]

    # A summary request in a workspace with no invoices goes to clause search instead of inventing an invoice summary.
    c = f.ask(clients["03_Cedar_Fulfilment"], "Summarise the most recent invoice")["message"]
    assert c["meta"]["path"] != "summary"
