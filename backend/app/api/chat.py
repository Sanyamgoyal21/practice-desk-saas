"""Client-scoped chat, conversations, citations and raw evidence search."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import AuthContext, get_auth, get_client_or_404, get_conversation_or_404
from ..models import Citation, Conversation, Document, Message
from ..schemas import (
    ChatRequest,
    ChatResponse,
    CitationOut,
    ConversationDetail,
    ConversationOut,
    MessageOut,
    SearchRequest,
    SearchResponse,
)
from ..services.audit import audit
from ..services.chat import ask, run_search

router = APIRouter(tags=["chat"])


def _citations(db: Session, message_ids: list[str]) -> dict[str, list[CitationOut]]:
    out: dict[str, list[CitationOut]] = {m: [] for m in message_ids}
    if not message_ids:
        return out
    rows = db.execute(select(Citation, Document.filename).join(Document, Document.id == Citation.document_id)
                      .where(Citation.message_id.in_(message_ids)).order_by(Citation.rank)).all()
    for c, fname in rows:
        out[c.message_id].append(CitationOut(
            id=c.id, rank=c.rank, document_id=c.document_id, filename=fname, page=c.page_number, bbox=c.bbox, quote=c.quote,
            section_path=c.section_path, context_text=c.context_text, score=c.score,
            viewer_url=f"/documents/{c.document_id}?page={c.page_number}&citation={c.id}"))
    return out


def _message_out(m: Message, cits: list[CitationOut]) -> MessageOut:
    return MessageOut(id=m.id, role=m.role, content=m.content, meta=m.meta or {}, created_at=m.created_at, citations=cits)


@router.post("/clients/{client_id}/chat", response_model=ChatResponse)
def chat(client_id: str, body: ChatRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    conv = get_conversation_or_404(db, ctx, body.conversation_id) if body.conversation_id else None
    conv, msg, _ = ask(db, ctx.user.id, client, body.question, conv, body.document_ids)
    audit(db, "chat.asked", firm_id=client.firm_id, client_id=client.id, user_id=ctx.user.id, target_type="conversation",
          target_id=conv.id, status=msg.meta.get("status"), cache=msg.meta.get("cache", {}).get("status"))
    db.commit()
    return ChatResponse(conversation_id=conv.id, message=_message_out(msg, _citations(db, [msg.id])[msg.id]))


@router.get("/clients/{client_id}/conversations", response_model=list[ConversationOut])
def conversations(client_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    return list(db.scalars(select(Conversation).where(
        Conversation.client_id == client.id, Conversation.firm_id == ctx.firm.id, Conversation.user_id == ctx.user.id,
    ).order_by(Conversation.updated_at.desc()).limit(50)))


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def conversation_detail(conversation_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = get_conversation_or_404(db, ctx, conversation_id)
    msgs = list(db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at, Message.id)))
    cits = _citations(db, [m.id for m in msgs])
    return ConversationDetail(id=conv.id, client_id=conv.client_id, title=conv.title, created_at=conv.created_at,
                              updated_at=conv.updated_at, messages=[_message_out(m, cits[m.id]) for m in msgs])


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = get_conversation_or_404(db, ctx, conversation_id)
    db.delete(conv)
    db.commit()


@router.get("/citations/{citation_id}", response_model=CitationOut)
def citation(citation_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    c = db.get(Citation, citation_id)
    if c is None:
        raise HTTPException(404, "Citation not found")
    msg = db.get(Message, c.message_id)
    get_conversation_or_404(db, ctx, msg.conversation_id)  # owner + firm + client assignment re-checked
    return next(x for x in _citations(db, [msg.id])[msg.id] if x.id == c.id)


@router.post("/clients/{client_id}/search", response_model=SearchResponse)
def search_evidence(client_id: str, body: SearchRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    return SearchResponse(**{k: v for k, v in run_search(db, client, body.query, body.document_ids, body.top_k).items()
                             if k in SearchResponse.model_fields})
