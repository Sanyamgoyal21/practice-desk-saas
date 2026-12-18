"""Registration, login, refresh-token rotation, logout and firm switching."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import AuthContext, get_auth, get_current_user_and_firm
from ..models import (
    ClientMembership,
    Client,
    Firm,
    FirmMembership,
    Invitation,
    RefreshToken,
    Role,
    User,
)
from ..schemas import (
    FirmSummary,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    SwitchFirmRequest,
    TokenResponse,
    UserOut,
)
from ..security import (
    create_access_token,
    hash_password,
    new_opaque_token,
    sha256_hex,
    verify_password,
)
from ..services.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "pd_refresh"


def _firms_for(db: Session, user: User) -> list[FirmSummary]:
    rows = db.execute(
        select(FirmMembership, Firm)
        .join(Firm, Firm.id == FirmMembership.firm_id)
        .where(FirmMembership.user_id == user.id)
        .order_by(FirmMembership.created_at)
    ).all()
    return [FirmSummary(id=f.id, name=f.name, role=m.role) for m, f in rows]


def _issue(db: Session, response: Response, user: User, firm_id: str | None) -> TokenResponse:
    s = get_settings()
    access, expires_in = create_access_token(user.id, firm_id)
    refresh, refresh_hash = new_opaque_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            firm_id=firm_id,
            token_hash=refresh_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(days=s.refresh_token_days),
        )
    )
    db.commit()
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        max_age=s.refresh_token_days * 86400,
        path="/api/auth",
    )
    firms = _firms_for(db, user)
    active = next((f for f in firms if f.id == firm_id), None)
    return TokenResponse(
        access_token=access,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
        active_firm=active,
        firms=firms,
    )


def _accept_invitation(db: Session, user: User, token: str) -> Invitation:
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == sha256_hex(token)))
    now = datetime.now(timezone.utc)
    if not inv or inv.accepted_at is not None or inv.expires_at < now:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invitation is invalid, expired or already used")
    if inv.email.lower() != user.email.lower():
        # An invitation is bound to the invited address; a different sign-up cannot use it.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invitation was issued to a different email")
    exists = db.scalar(
        select(FirmMembership).where(FirmMembership.firm_id == inv.firm_id, FirmMembership.user_id == user.id)
    )
    if not exists:
        db.add(FirmMembership(firm_id=inv.firm_id, user_id=user.id, role=inv.role))
    for cid in inv.client_ids or []:
        client = db.get(Client, cid)
        if client and client.firm_id == inv.firm_id:
            if not db.scalar(
                select(ClientMembership).where(
                    ClientMembership.client_id == cid, ClientMembership.user_id == user.id
                )
            ):
                db.add(ClientMembership(firm_id=inv.firm_id, client_id=cid, user_id=user.id))
    inv.accepted_at = now
    audit(db, "invitation.accepted", firm_id=inv.firm_id, user_id=user.id, target_type="invitation", target_id=inv.id)
    return inv


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(body: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    if body.invite_token:
        inv = _accept_invitation(db, user, body.invite_token)
        firm_id = inv.firm_id
    else:
        # Self-serve sign-up always creates a brand-new practice owned by this user.
        # It can never attach the user to an existing firm.
        firm = Firm(name=(body.firm_name or f"{body.full_name.strip()}'s Practice").strip())
        db.add(firm)
        db.flush()
        db.add(FirmMembership(firm_id=firm.id, user_id=user.id, role=Role.owner.value))
        firm_id = firm.id
        audit(db, "firm.created", firm_id=firm.id, user_id=user.id, target_type="firm", target_id=firm.id)
    audit(db, "user.registered", firm_id=firm_id, user_id=user.id, target_type="user", target_id=user.id)
    db.commit()
    return _issue(db, response, user, firm_id)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    firms = _firms_for(db, user)
    return _issue(db, response, user, firms[0].id if firms else None)


@router.post("/refresh", response_model=TokenResponse)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No refresh token")
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(token)))
    now = datetime.now(timezone.utc)
    if not row or row.revoked_at is not None or row.expires_at < now:
        if row and row.revoked_at is not None:
            # Reuse of a rotated token: revoke the whole family for this user (theft signal).
            for t in db.scalars(select(RefreshToken).where(RefreshToken.user_id == row.user_id)):
                t.revoked_at = t.revoked_at or now
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token invalid or expired")
    row.revoked_at = now  # rotation
    user = db.get(User, row.user_id)
    firm_id = row.firm_id
    if firm_id and not db.scalar(
        select(FirmMembership).where(FirmMembership.user_id == user.id, FirmMembership.firm_id == firm_id)
    ):
        firm_id = None
    return _issue(db, response, user, firm_id)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE)
    if token:
        row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(token)))
        if row and row.revoked_at is None:
            row.revoked_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
    response.status_code = 204
    return response


@router.post("/switch-firm", response_model=TokenResponse)
def switch_firm(
    body: SwitchFirmRequest, request: Request, response: Response, db: Session = Depends(get_db)
):
    user, _ = get_current_user_and_firm(request, db)
    if not db.scalar(
        select(FirmMembership).where(FirmMembership.user_id == user.id, FirmMembership.firm_id == body.firm_id)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firm not found")
    return _issue(db, response, user, body.firm_id)


@router.post("/accept-invitation", response_model=TokenResponse)
def accept_invitation(body: dict, request: Request, response: Response, db: Session = Depends(get_db)):
    """For an existing account that has been invited to another firm."""
    user, _ = get_current_user_and_firm(request, db)
    inv = _accept_invitation(db, user, str(body.get("invite_token", "")))
    db.commit()
    return _issue(db, response, user, inv.firm_id)


@router.get("/me", response_model=MeResponse)
def me(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    firms = _firms_for(db, ctx.user)
    return MeResponse(
        user=UserOut.model_validate(ctx.user),
        active_firm=FirmSummary(id=ctx.firm.id, name=ctx.firm.name, role=ctx.role),
        firms=firms,
    )
