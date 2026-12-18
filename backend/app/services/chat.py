"""Chat orchestration: client-scoped conversation, repeat-query cache, answer, persisted citations."""
from __future__ import annotations

import time
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Citation, Client, Conversation, DocStatus, Document, Message, utcnow
from ..retrieval.answer import ANSWER_VERSION, Answer, answer_question
from ..retrieval.llm import rewrite_with_llm, writer_tag
from ..retrieval.search import model_tag, ready_counts, search
from . import cache


def validate_document_filter(db: Session, client: Client, document_ids: list[str] | None) -> list[str] | None:
    if not document_ids:
        return None
    ids = list(dict.fromkeys(document_ids))
    found = set(db.scalars(select(Document.id).where(Document.id.in_(ids), Document.client_id == client.id,
                                                     Document.firm_id == client.firm_id)))
    if len(found) != len(ids):
        raise HTTPException(404, "One or more documents are not in this client workspace")
    return ids


def _answer_tag() -> str:
    return f"answer|{ANSWER_VERSION}|{model_tag()}|{writer_tag()}"


def get_answer(db: Session, client: Client, question: str, document_ids: list[str] | None) -> Answer:
    t0 = time.time()
    db.refresh(client)
    version = client.index_version
    ready, pending = ready_counts(db, client.firm_id, client.id)
    key = cache.make_key(client.firm_id, client.id, question, document_ids, version, _answer_tag())
    cached = cache.get(db, key, client.firm_id, client.id)
    if cached is not None:
        ans = Answer.from_payload(cached)
        cache_info = {"status": "hit", "index_version": version}
    else:
        if ready == 0:
            ans = Answer("Not found in the indexed documents. No document in this client workspace is ready yet, "
                         "so nothing could be searched.", "not_found", [], {"path": "none"})
        else:
            ans, _hits, smeta = answer_question(db, client.firm_id, client.id, question, document_ids)
            ans.meta["retrieval"] = smeta
            ans = rewrite_with_llm(question, ans)
        db.refresh(client)
        if client.index_version == version:  # never store an answer computed across an index change
            cache.put(db, key, client.firm_id, client.id, version, question, ans.to_payload())
            cache_info = {"status": "miss", "stored": True, "index_version": version}
        else:
            cache_info = {"status": "miss", "stored": False, "index_version": version}
    ans.meta["cache"] = cache_info
    ans.meta["ready_documents"] = ready
    ans.meta["pending_documents"] = pending
    ans.meta["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
    if pending:
        ans.meta["pending_note"] = (f"{pending} document(s) in this workspace are still processing and were not searched.")
    return ans


def ask(db: Session, user_id: str, client: Client, question: str, conversation: Conversation | None,
        document_ids: list[str] | None) -> tuple[Conversation, Message, list[Citation]]:
    if conversation is not None and conversation.client_id != client.id:
        raise HTTPException(404, "Conversation not found in this client workspace")
    document_ids = validate_document_filter(db, client, document_ids)
    if conversation is None:
        conversation = Conversation(firm_id=client.firm_id, client_id=client.id, user_id=user_id,
                                    title=question.strip()[:120])
        db.add(conversation)
        db.flush()
    db.add(Message(conversation_id=conversation.id, role="user", content=question.strip(),
                   meta={"document_ids": document_ids} if document_ids else {}))
    db.commit()

    ans = get_answer(db, client, question, document_ids)
    msg = Message(conversation_id=conversation.id, role="assistant", content=ans.text,
                  meta={"status": ans.status, **ans.meta})
    db.add(msg)
    db.flush()
    cits = []
    for i, e in enumerate(ans.evidence, 1):
        c = Citation(message_id=msg.id, rank=i, document_id=e.document_id, chunk_id=e.chunk_id, page_number=e.page,
                     bbox=e.bbox, quote=e.quote, section_path=e.section_path or "", context_text=e.context_text or "",
                     score=e.score)
        db.add(c)
        cits.append(c)
    conversation.updated_at = utcnow()
    db.commit()
    return conversation, msg, cits


def run_search(db: Session, client: Client, query: str, document_ids: list[str] | None, top_k: int) -> dict[str, Any]:
    db.refresh(client)
    version = client.index_version
    ready, pending = ready_counts(db, client.firm_id, client.id)
    document_ids = validate_document_filter(db, client, document_ids)
    key = cache.make_key(client.firm_id, client.id, query, document_ids, version, f"search|{top_k}|{model_tag()}")
    cached = cache.get(db, key, client.firm_id, client.id)
    if cached is not None:
        return {**cached, "ready_documents": ready, "pending_documents": pending,
                "cache": {"status": "hit", "index_version": version}}
    hits, meta = search(db, client.firm_id, client.id, query, document_ids, top_k=top_k)
    payload = {
        "query": query,
        "index_version": version,
        "hits": [{
            "chunk_id": h.chunk.id, "document_id": h.chunk.document_id, "filename": h.chunk.filename, "page": h.chunk.page,
            "section_path": h.chunk.section_path, "chunk_type": h.chunk.chunk_type, "text": h.chunk.text,
            "context_text": h.chunk.context_text[:1500], "bbox": h.chunk.bbox, "score": round(h.score, 4),
            "scores": {"bm25": round(h.bm25, 4), "dense": None if h.dense is None else round(h.dense, 4),
                       "fused": round(h.fused, 5), "rerank": None if h.rerank is None else round(h.rerank, 4)},
        } for h in hits],
        "meta": meta,
    }
    db.refresh(client)
    stored = client.index_version == version
    if stored:
        cache.put(db, key, client.firm_id, client.id, version, query, payload)
    return {**payload, "ready_documents": ready, "pending_documents": pending,
            "cache": {"status": "miss", "stored": stored, "index_version": version}}


def ready_document_count(db: Session, client: Client) -> int:
    return len(list(db.scalars(select(Document.id).where(Document.client_id == client.id, Document.status == DocStatus.ready.value))))
