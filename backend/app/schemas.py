"""Pydantic request/response models — the public API contract (also rendered at /docs)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

RoleLiteral = Literal["owner", "admin", "accountant", "client_user"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ auth
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    firm_name: str | None = Field(default=None, max_length=200)
    invite_token: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class SwitchFirmRequest(BaseModel):
    firm_id: str


class FirmSummary(BaseModel):
    id: str
    name: str
    role: RoleLiteral


class UserOut(ORM):
    id: str
    email: str
    full_name: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
    active_firm: FirmSummary | None
    firms: list[FirmSummary]


class MeResponse(BaseModel):
    user: UserOut
    active_firm: FirmSummary
    firms: list[FirmSummary]


# ------------------------------------------------------------------ firms
class FirmCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class FirmOut(ORM):
    id: str
    name: str
    created_at: datetime


class MemberOut(BaseModel):
    user_id: str
    email: str
    full_name: str
    role: RoleLiteral
    client_ids: list[str]


class InvitationCreate(BaseModel):
    email: EmailStr
    role: RoleLiteral = "accountant"
    client_ids: list[str] = []


class InvitationOut(BaseModel):
    id: str
    email: str
    role: str
    client_ids: list[str]
    expires_at: datetime
    accepted_at: datetime | None
    invite_token: str | None = None  # returned once, at creation time
    invite_link: str | None = None


class InvitationAccept(BaseModel):
    invite_token: str


class RoleUpdate(BaseModel):
    role: RoleLiteral


# ------------------------------------------------------------------ clients
class ClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    gstin: str | None = None


class ClientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    gstin: str | None = None


class ClientOut(ORM):
    id: str
    firm_id: str
    name: str
    description: str
    gstin: str | None
    index_version: int
    created_at: datetime


class ClientDetail(ClientOut):
    document_counts: dict[str, int]
    members: list[MemberOut]


class ClientMemberAdd(BaseModel):
    user_id: str


# ------------------------------------------------------------------ documents
class JobOut(ORM):
    id: str
    stage: str
    status: str
    attempts: int
    max_attempts: int
    run_after: datetime
    last_error: str | None
    fault_injection: str | None
    started_at: datetime | None
    finished_at: datetime | None


class DocumentOut(ORM):
    id: str
    client_id: str
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    failed_stage: str | None
    error_code: str | None
    error_message: str | None
    doc_type: str | None
    page_count: int | None
    ocr_pages: int
    mean_ocr_confidence: float | None
    warning_count: int
    created_at: datetime
    updated_at: datetime
    ready_at: datetime | None


class DocumentStatusOut(BaseModel):
    document_id: str
    status: str
    failed_stage: str | None
    error_code: str | None
    error_message: str | None
    job: JobOut | None
    events: list[dict[str, Any]]


class UploadResult(BaseModel):
    filename: str
    accepted: bool
    duplicate: bool = False
    document_id: str | None = None
    job_id: str | None = None
    status: str | None = None
    error_code: str | None = None
    error: str | None = None


class UploadResponse(BaseModel):
    results: list[UploadResult]


class Provenance(BaseModel):
    document_id: str
    page: int | None
    bbox: list[float] | None
    anchor_text: str | None
    method: str
    confidence: float | None


class FieldOut(BaseModel):
    name: str
    group: str
    value: str | None
    numeric_value: float | None
    source: Provenance


class LineItemOut(BaseModel):
    row_index: int
    sku: str | None
    description: str | None
    hsn: str | None
    quantity: float | None
    uom: str | None
    unit_price: float | None
    tax_rate: str | None
    amount: float | None
    raw_cells: dict[str, Any]
    source: Provenance


class PartyOut(BaseModel):
    role: str
    name: str | None
    gstin: str | None
    source: Provenance


class WarningOut(BaseModel):
    code: str
    severity: str
    message: str
    page: int | None
    bbox: list[float] | None
    anchor_text: str | None
    confidence: float | None


class TableOut(BaseModel):
    page: int
    table_index: int
    bbox: list[float] | None
    header: list[str]
    rows: list[dict[str, Any]]


class PageOut(BaseModel):
    page: int
    width: float
    height: float
    method: str
    rotation_applied: int
    ocr_confidence: float | None
    text: str
    layout: dict[str, Any]
    image_url: str | None


class ExtractionOut(BaseModel):
    document: DocumentOut
    pages: list[PageOut]
    fields: list[FieldOut]
    line_items: list[LineItemOut]
    parties: list[PartyOut]
    tables: list[TableOut]
    warnings: list[WarningOut]
    reconciliation: dict[str, Any]


# ------------------------------------------------------------------ chat
class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = None
    document_ids: list[str] | None = None  # restrict to specific documents (None = all READY docs)


class CitationOut(BaseModel):
    id: str
    rank: int
    document_id: str
    filename: str
    page: int
    bbox: list[float] | None
    quote: str
    section_path: str
    context_text: str
    score: float | None
    viewer_url: str


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    meta: dict[str, Any]
    created_at: datetime
    citations: list[CitationOut] = []


class ConversationOut(ORM):
    id: str
    client_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ChatResponse(BaseModel):
    conversation_id: str
    message: MessageOut


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    document_ids: list[str] | None = None
    top_k: int = Field(default=8, ge=1, le=30)


class SearchHit(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    page: int
    section_path: str
    chunk_type: str
    text: str
    context_text: str
    bbox: list[float] | None
    score: float
    scores: dict[str, float | None]


class SearchResponse(BaseModel):
    query: str
    index_version: int
    ready_documents: int
    pending_documents: int
    cache: dict[str, Any]
    hits: list[SearchHit]


class ActivityOut(BaseModel):
    id: int
    action: str
    user_id: str | None
    client_id: str | None
    target_type: str | None
    target_id: str | None
    detail: dict[str, Any]
    created_at: datetime
    actor_name: str | None = None
    client_name: str | None = None


class FirmDocumentOut(DocumentOut):
    """A document in the firm-wide list, with the workspace it belongs to and its job state."""
    client_name: str
    job_stage: str | None = None
    job_status: str | None = None
    job_attempts: int | None = None
