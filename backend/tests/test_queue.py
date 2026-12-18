"""Durable job queue: per-firm fairness, crashed-worker recovery, status transitions."""
from __future__ import annotations

from datetime import timedelta

import pymupdf

from conftest import Firm, process_all, uniq


def tiny_pdf(label: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), f"Invoice {label}", fontsize=16)
    page.insert_text((72, 110), f"Supplier: Tiny Supplies {label}", fontsize=11)
    page.insert_text((72, 130), "Total: INR 100.00", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def test_status_transitions_and_fairness(api):
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import ProcessingJob
    from app.worker.queue import claim_next

    process_all()  # start from an empty queue
    a, b = Firm(api), Firm(api)
    ca, cb = a.client(), b.client()
    a_docs = [r["document_id"] for r in a.upload(ca, raw=[(f"a{i}.pdf", tiny_pdf(uniq("A"))) for i in range(4)])]
    b_docs = [r["document_id"] for r in b.upload(cb, raw=[("b.pdf", tiny_pdf(uniq("B")))])]
    assert all(d["status"] == "QUEUED" for d in a.documents(ca))

    s = get_settings()
    old = s.max_running_jobs_per_firm
    s.max_running_jobs_per_firm = 2
    db = SessionLocal()
    try:
        order = []
        for _ in range(4):
            job = claim_next(db, "fairness-test")
            order.append(None if job is None else job.firm_id)
        # Firm A uploaded first and has more jobs, but B is served before A's second job; A is capped at 2.
        assert order == [a.firm_id, b.firm_id, a.firm_id, None]
        assert {d["status"] for d in a.documents(ca)} == {"PROCESSING", "QUEUED"}
        # Put the claimed jobs back (as if their leases expired) and let the real worker finish everything.
        for j in db.query(ProcessingJob).filter(ProcessingJob.lease_owner == "fairness-test"):
            j.lease_expires_at = j.lease_expires_at - timedelta(days=1)
        db.commit()
    finally:
        db.close()
        s.max_running_jobs_per_firm = old
    process_all()
    assert all(d["status"] == "READY" for d in a.documents(ca) + b.documents(cb))
    for d in a_docs + b_docs:
        st = api.get(f"/api/documents/{d}/status", headers=a.owner if d in a_docs else b.owner).json()
        events = [e["event"] for e in st["events"]]
        assert events[0] == "queued" and events[-1] == "stage_succeeded" and "claimed" in events


def test_crashed_worker_lease_is_recovered(api):
    from app.db import SessionLocal
    from app.models import ProcessingJob
    from app.worker.queue import claim_next, recover_expired_leases

    process_all()
    f = Firm(api)
    cid = f.client()
    doc_id = f.upload(cid, raw=[("crash.pdf", tiny_pdf(uniq("C")))])[0]["document_id"]
    db = SessionLocal()
    try:
        job = claim_next(db, "worker-that-dies")
        assert job is not None and job.document_id == doc_id
        job.lease_expires_at = job.lease_expires_at - timedelta(days=1)  # the worker vanished mid-job
        db.commit()
        assert recover_expired_leases(db) == 1
        db.expire_all()
        assert db.get(ProcessingJob, job.id).status == "queued"
    finally:
        db.close()
    process_all()
    st = api.get(f"/api/documents/{doc_id}/status", headers=f.owner).json()
    assert st["status"] == "READY" and st["job"]["attempts"] == 2
    assert "lease_expired_requeued" in [e["event"] for e in st["events"]]
