"""Request-scoped auth context and the tenant/client access checks.

Rules (enforced server-side on every request; nothing from the client is trusted):
  * The active firm comes from the signed access token, and membership is re-verified in the DB.
  * Objects belonging to another firm are reported as 404 (no existence leak).
  * Same-firm objects in a client workspace the user is not assigned to are reported as 403.
  * Owners/admins can access every client in their firm; accountants and client users only the
    client workspaces they are assigned to.
"""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import (
    Client,
    ClientMembership,
    Conversation,
    Document,
    Firm,
    FirmMembership,
    Role,
    User,
)
from .security import decode_access_token

ADMIN_ROLES = {Role.owner.value, Role.admin.value}
STAFF_ROLES = {Role.owner.value, Role.admin.value, Role.accountant.value}


@dataclass
class AuthContext:
    user: User
    firm: Firm
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role in ADMIN_ROLES

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES


def _bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    # Tokens are accepted only in the Authorization header (never in URLs, which leak into logs/history).
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")


def get_current_user_and_firm(request: Request, db: Session = Depends(get_db)) -> tuple[User, str | None]:
    token = _bearer(request)
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    return user, payload.get("fid")


def get_auth(
    request: Request, db: Session = Depends(get_db)
) -> AuthContext:
    user, firm_id = get_current_user_and_firm(request, db)
    if not firm_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No active firm for this session")
    membership = db.scalar(
        select(FirmMembership).where(
            FirmMembership.user_id == user.id, FirmMembership.firm_id == firm_id
        )
    )
    if not membership:
        # Membership revoked after the token was issued, or a forged claim.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not a member of this firm")
    return AuthContext(user=user, firm=membership.firm, role=membership.role)


def require_admin(ctx: AuthContext = Depends(get_auth)) -> AuthContext:
    if not ctx.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Firm owner or admin role required")
    return ctx


def require_staff(ctx: AuthContext) -> None:
    if not ctx.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Accountant role or higher required")


# ------------------------------------------------------------------ access checks
def accessible_client_ids(db: Session, ctx: AuthContext) -> list[str]:
    if ctx.is_admin:
        return list(db.scalars(select(Client.id).where(Client.firm_id == ctx.firm.id)))
    return list(
        db.scalars(
            select(ClientMembership.client_id).where(
                ClientMembership.user_id == ctx.user.id,
                ClientMembership.firm_id == ctx.firm.id,
            )
        )
    )


def can_access_client(db: Session, ctx: AuthContext, client: Client) -> bool:
    if client.firm_id != ctx.firm.id:
        return False
    if ctx.is_admin:
        return True
    return (
        db.scalar(
            select(ClientMembership.id).where(
                ClientMembership.client_id == client.id,
                ClientMembership.user_id == ctx.user.id,
            )
        )
        is not None
    )


def get_client_or_404(db: Session, ctx: AuthContext, client_id: str) -> Client:
    client = db.get(Client, client_id)
    if client is None or client.firm_id != ctx.firm.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client workspace not found")
    if not can_access_client(db, ctx, client):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not assigned to this client workspace")
    return client


def get_document_or_404(db: Session, ctx: AuthContext, document_id: str) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.firm_id != ctx.firm.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    get_client_or_404(db, ctx, doc.client_id)
    return doc


def get_conversation_or_404(db: Session, ctx: AuthContext, conversation_id: str) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.firm_id != ctx.firm.id or conv.user_id != ctx.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    get_client_or_404(db, ctx, conv.client_id)
    return conv
