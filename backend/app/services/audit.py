from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from ..models import AuditLog

log = logging.getLogger("practice_desk.audit")


def audit(
    db: Session,
    action: str,
    *,
    firm_id: str | None = None,
    client_id: str | None = None,
    user_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    **detail: Any,
) -> None:
    """Append an audit record in the caller's transaction. Never log document content."""
    db.add(
        AuditLog(
            firm_id=firm_id,
            client_id=client_id,
            user_id=user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
        )
    )
    log.info("audit action=%s firm=%s client=%s target=%s:%s", action, firm_id, client_id, target_type, target_id)
