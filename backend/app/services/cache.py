"""Retrieval cache: reuse of query preparation + ranked evidence for a repeated question.

Key = sha256(firm_id | client_id | normalized query | document filter | index_version |
             embedding model | reranker | retrieval pipeline version)

* Scope: rows carry firm_id/client_id and lookups always filter on them, so a key collision across
  tenants is impossible even in principle.
* Freshness: index_version is bumped in the same transaction that makes a document READY (or deletes
  it). Old keys can never match again, and the client's rows are also deleted explicitly.
* Bounds: TTL (cache_ttl_seconds) and at most cache_max_entries_per_client rows per client (oldest evicted).
* Model change: model names/versions are in the key, so changing them bypasses old entries.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import RetrievalCache

RETRIEVAL_PIPELINE_VERSION = "r3"


def normalize_query(q: str) -> str:
    q = q.lower().strip()
    q = re.sub(r"[^\w\s\-/%.]", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def make_key(firm_id: str, client_id: str, query: str, document_ids: list[str] | None, index_version: int,
             model_tag: str) -> str:
    parts = [
        firm_id,
        client_id,
        normalize_query(query),
        ",".join(sorted(document_ids)) if document_ids else "*",
        str(index_version),
        model_tag,
        RETRIEVAL_PIPELINE_VERSION,
    ]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def get(db: Session, key: str, firm_id: str, client_id: str) -> dict[str, Any] | None:
    row = db.get(RetrievalCache, key)
    now = datetime.now(timezone.utc)
    if row is None or row.firm_id != firm_id or row.client_id != client_id:
        return None
    if row.expires_at < now:
        db.delete(row)
        db.commit()
        return None
    row.hits += 1
    row.last_hit_at = now
    db.commit()
    return row.payload


def put(db: Session, key: str, firm_id: str, client_id: str, index_version: int, query: str,
        payload: dict[str, Any]) -> None:
    s = get_settings()
    now = datetime.now(timezone.utc)
    # Ensure payload is plain JSON (no numpy types).
    payload = json.loads(json.dumps(payload, default=float))
    try:
        db.merge(RetrievalCache(
            key=key, firm_id=firm_id, client_id=client_id, index_version=index_version,
            normalized_query=normalize_query(query), payload=payload, hits=0, created_at=now,
            expires_at=now + timedelta(seconds=s.cache_ttl_seconds),
        ))
        db.flush()
        n = db.scalar(select(func.count()).where(RetrievalCache.client_id == client_id))
        overflow = n - s.cache_max_entries_per_client
        if overflow > 0:
            old = list(db.scalars(
                select(RetrievalCache.key).where(RetrievalCache.client_id == client_id)
                .order_by(RetrievalCache.created_at).limit(overflow)
            ))
            db.execute(delete(RetrievalCache).where(RetrievalCache.key.in_(old)))
        db.commit()
    except IntegrityError:  # concurrent identical insert — harmless
        db.rollback()


def invalidate_client_cache(db: Session, firm_id: str, client_id: str) -> int:
    res = db.execute(
        delete(RetrievalCache).where(RetrievalCache.firm_id == firm_id, RetrievalCache.client_id == client_id)
    )
    db.commit()
    return res.rowcount or 0
