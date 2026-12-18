"""Client workspaces and their member assignments."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import AuthContext, accessible_client_ids, get_auth, get_client_or_404, require_admin
from ..models import AuditLog, Client, ClientMembership, Document, FirmMembership, User
from ..schemas import (
    ActivityOut,
    ClientCreate,
    ClientDetail,
    ClientMemberAdd,
    ClientOut,
    ClientUpdate,
    MemberOut,
)
from ..services.audit import audit

router = APIRouter(prefix="/clients", tags=["clients"])


def _client_members(db: Session, client: Client) -> list[MemberOut]:
    rows = db.execute(
        select(User, FirmMembership.role)
        .join(ClientMembership, ClientMembership.user_id == User.id)
        .join(FirmMembership, (FirmMembership.user_id == User.id) & (FirmMembership.firm_id == client.firm_id))
        .where(ClientMembership.client_id == client.id)
        .order_by(User.full_name)
    ).all()
    return [MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=r, client_ids=[client.id]) for u, r in rows]


@router.post("", response_model=ClientOut, status_code=201)
def create_client(body: ClientCreate, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    client = Client(firm_id=ctx.firm.id, name=body.name.strip(), description=body.description, gstin=body.gstin, created_by=ctx.user.id)
    db.add(client)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A client with this name already exists in your firm")
    audit(db, "client.created", firm_id=ctx.firm.id, client_id=client.id, user_id=ctx.user.id, target_type="client", target_id=client.id)
    db.commit()
    return client


@router.get("", response_model=list[ClientOut])
def list_clients(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    ids = accessible_client_ids(db, ctx)
    if not ids:
        return []
    return list(db.scalars(select(Client).where(Client.firm_id == ctx.firm.id, Client.id.in_(ids)).order_by(Client.name)))


@router.get("/{client_id}", response_model=ClientDetail)
def get_client(client_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    counts = {"QUEUED": 0, "PROCESSING": 0, "READY": 0, "FAILED": 0}
    for st, n in db.execute(
        select(Document.status, func.count()).where(Document.client_id == client.id).group_by(Document.status)
    ):
        counts[st] = n
    out = ClientDetail.model_validate(
        {**ClientOut.model_validate(client).model_dump(), "document_counts": counts, "members": _client_members(db, client)}
    )
    return out


@router.patch("/{client_id}", response_model=ClientOut)
def update_client(client_id: str, body: ClientUpdate, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(client, k, v.strip() if isinstance(v, str) else v)
    try:
        audit(db, "client.updated", firm_id=ctx.firm.id, client_id=client.id, user_id=ctx.user.id, target_type="client", target_id=client.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A client with this name already exists in your firm")
    return client


@router.post("/{client_id}/members", response_model=list[MemberOut], status_code=201)
def assign_member(client_id: str, body: ClientMemberAdd, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    fm = db.scalar(select(FirmMembership).where(FirmMembership.firm_id == ctx.firm.id, FirmMembership.user_id == body.user_id))
    if not fm:
        # Cannot assign someone from outside the firm.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User is not a member of this firm")
    if fm.role == "client_user":
        existing = db.scalar(select(func.count()).where(ClientMembership.user_id == body.user_id, ClientMembership.firm_id == ctx.firm.id))
        if existing:
            raise HTTPException(status.HTTP_409_CONFLICT, "A client user can belong to only one client workspace")
    if not db.scalar(select(ClientMembership).where(ClientMembership.client_id == client.id, ClientMembership.user_id == body.user_id)):
        db.add(ClientMembership(firm_id=ctx.firm.id, client_id=client.id, user_id=body.user_id))
        audit(db, "client.member_assigned", firm_id=ctx.firm.id, client_id=client.id, user_id=ctx.user.id, target_type="user", target_id=body.user_id)
        db.commit()
    return _client_members(db, client)


@router.delete("/{client_id}/members/{user_id}", status_code=204)
def unassign_member(client_id: str, user_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    cm = db.scalar(select(ClientMembership).where(ClientMembership.client_id == client.id, ClientMembership.user_id == user_id))
    if not cm:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found")
    db.delete(cm)
    audit(db, "client.member_unassigned", firm_id=ctx.firm.id, client_id=client.id, user_id=ctx.user.id, target_type="user", target_id=user_id)
    db.commit()


@router.get("/{client_id}/activity", response_model=list[ActivityOut])
def client_activity(client_id: str, limit: int = 30, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client = get_client_or_404(db, ctx, client_id)
    rows = db.scalars(
        select(AuditLog).where(AuditLog.firm_id == ctx.firm.id, AuditLog.client_id == client.id).order_by(AuditLog.id.desc()).limit(min(limit, 100))
    )
    return [ActivityOut.model_validate(r, from_attributes=True) for r in rows]
