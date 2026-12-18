"""Firm (tenant) management: profile, members, roles, invitations, dashboard stats, activity."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import AuthContext, accessible_client_ids, get_auth, require_admin
from ..models import (
    AuditLog,
    Client,
    ClientMembership,
    Document,
    Firm,
    FirmMembership,
    Invitation,
    Role,
    User,
)
from ..schemas import (
    ActivityOut,
    FirmCreate,
    FirmOut,
    InvitationCreate,
    InvitationOut,
    MemberOut,
    RoleUpdate,
)
from ..security import new_opaque_token
from ..services.audit import audit

router = APIRouter(prefix="/firms", tags=["firms"])


def _members(db: Session, firm_id: str) -> list[MemberOut]:
    rows = db.execute(
        select(FirmMembership, User)
        .join(User, User.id == FirmMembership.user_id)
        .where(FirmMembership.firm_id == firm_id)
        .order_by(User.full_name)
    ).all()
    assignments: dict[str, list[str]] = {}
    for cm in db.scalars(select(ClientMembership).where(ClientMembership.firm_id == firm_id)):
        assignments.setdefault(cm.user_id, []).append(cm.client_id)
    return [
        MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role, client_ids=assignments.get(u.id, []))
        for m, u in rows
    ]


@router.post("", response_model=FirmOut, status_code=201)
def create_firm(body: FirmCreate, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """An existing user can start another, independent practice (they become its owner)."""
    firm = Firm(name=body.name.strip())
    db.add(firm)
    db.flush()
    db.add(FirmMembership(firm_id=firm.id, user_id=ctx.user.id, role=Role.owner.value))
    audit(db, "firm.created", firm_id=firm.id, user_id=ctx.user.id, target_type="firm", target_id=firm.id)
    db.commit()
    return firm


@router.get("/current", response_model=FirmOut)
def current_firm(ctx: AuthContext = Depends(get_auth)):
    return ctx.firm


@router.patch("/current", response_model=FirmOut)
def rename_firm(body: FirmCreate, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    firm = db.get(Firm, ctx.firm.id)
    firm.name = body.name.strip()
    audit(db, "firm.renamed", firm_id=firm.id, user_id=ctx.user.id, target_type="firm", target_id=firm.id)
    db.commit()
    return firm


@router.get("/members", response_model=list[MemberOut])
def list_members(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    if not ctx.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Client users cannot list firm members")
    return _members(db, ctx.firm.id)


@router.patch("/members/{user_id}", response_model=MemberOut)
def update_member_role(
    user_id: str, body: RoleUpdate, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)
):
    m = db.scalar(select(FirmMembership).where(FirmMembership.firm_id == ctx.firm.id, FirmMembership.user_id == user_id))
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    if (m.role == Role.owner.value or body.role == Role.owner.value) and ctx.role != Role.owner.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can grant or change the owner role")
    if m.role == Role.owner.value and body.role != Role.owner.value:
        owners = db.scalar(
            select(func.count()).where(FirmMembership.firm_id == ctx.firm.id, FirmMembership.role == Role.owner.value)
        )
        if owners <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, "A firm must keep at least one owner")
    m.role = body.role
    audit(db, "member.role_changed", firm_id=ctx.firm.id, user_id=ctx.user.id, target_type="user", target_id=user_id, role=body.role)
    db.commit()
    return next(x for x in _members(db, ctx.firm.id) if x.user_id == user_id)


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    m = db.scalar(select(FirmMembership).where(FirmMembership.firm_id == ctx.firm.id, FirmMembership.user_id == user_id))
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    if m.role == Role.owner.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "Owners cannot be removed")
    for cm in db.scalars(
        select(ClientMembership).where(ClientMembership.firm_id == ctx.firm.id, ClientMembership.user_id == user_id)
    ):
        db.delete(cm)
    db.delete(m)
    audit(db, "member.removed", firm_id=ctx.firm.id, user_id=ctx.user.id, target_type="user", target_id=user_id)
    db.commit()


@router.post("/invitations", response_model=InvitationOut, status_code=201)
def create_invitation(body: InvitationCreate, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    if body.role == Role.owner.value and ctx.role != Role.owner.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can invite another owner")
    for cid in body.client_ids:
        c = db.get(Client, cid)
        if not c or c.firm_id != ctx.firm.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Client {cid} not found in this firm")
    if body.role == Role.client_user.value and len(body.client_ids) != 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A client user must be invited to exactly one client workspace")
    token, token_hash = new_opaque_token()
    inv = Invitation(
        firm_id=ctx.firm.id,
        email=body.email.lower(),
        role=body.role,
        client_ids=body.client_ids,
        token_hash=token_hash,
        invited_by=ctx.user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(inv)
    audit(db, "invitation.created", firm_id=ctx.firm.id, user_id=ctx.user.id, target_type="invitation", target_id=inv.id, role=body.role)
    db.commit()
    return InvitationOut(
        id=inv.id, email=inv.email, role=inv.role, client_ids=inv.client_ids, expires_at=inv.expires_at,
        accepted_at=None, invite_token=token, invite_link=f"/register?invite={token}",
    )


@router.get("/invitations", response_model=list[InvitationOut])
def list_invitations(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Invitation).where(Invitation.firm_id == ctx.firm.id).order_by(Invitation.created_at.desc()))
    return [
        InvitationOut(id=i.id, email=i.email, role=i.role, client_ids=i.client_ids or [], expires_at=i.expires_at, accepted_at=i.accepted_at)
        for i in rows
    ]


@router.get("/stats")
def firm_stats(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Dashboard numbers, computed only over the client workspaces this user can access."""
    client_ids = accessible_client_ids(db, ctx)
    counts = {"QUEUED": 0, "PROCESSING": 0, "READY": 0, "FAILED": 0}
    if client_ids:
        for st, n in db.execute(
            select(Document.status, func.count())
            .where(Document.firm_id == ctx.firm.id, Document.client_id.in_(client_ids))
            .group_by(Document.status)
        ):
            counts[st] = n
    recent = []
    if client_ids:
        rows = db.execute(
            select(Document, Client.name)
            .join(Client, Client.id == Document.client_id)
            .where(Document.firm_id == ctx.firm.id, Document.client_id.in_(client_ids))
            .order_by(Document.created_at.desc())
            .limit(8)
        ).all()
        recent = [
            {"id": d.id, "filename": d.filename, "client_id": d.client_id, "client_name": cname,
             "status": d.status, "created_at": d.created_at}
            for d, cname in rows
        ]
    return {
        "clients": len(client_ids),
        "documents": sum(counts.values()),
        "by_status": counts,
        "recent_uploads": recent,
    }


@router.get("/activity", response_model=list[ActivityOut])
def firm_activity(limit: int = 30, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    client_ids = accessible_client_ids(db, ctx)
    q = select(AuditLog).where(AuditLog.firm_id == ctx.firm.id)
    if not ctx.is_admin:
        q = q.where(AuditLog.client_id.in_(client_ids))
    rows = db.scalars(q.order_by(AuditLog.id.desc()).limit(min(limit, 100)))
    return [ActivityOut.model_validate(r, from_attributes=True) for r in rows]
