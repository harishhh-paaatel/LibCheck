"""Audit log writer.

`record()` only ADDS a row to the caller's session. It never commits. The row is saved
or discarded together with the change it describes, in the same transaction.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.services.common import paginate

REDACTED = "[redacted]"
# Keys that must never reach the audit log, whatever a caller passes in.
_SECRET_KEYS = {"token", "access_token", "refresh_token", "secret", "authorization"}


def sanitize(values: dict | None) -> dict | None:
    """Replace the value of any password/token-like key. (token_version is NOT secret.)"""
    if values is None:
        return None
    clean = {}
    for key, value in values.items():
        lowered = key.lower()
        if "password" in lowered or lowered in _SECRET_KEYS:
            clean[key] = REDACTED
        else:
            clean[key] = value
    return clean


def record(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    before: dict | None = None,
    after: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=sanitize(before),
        after=sanitize(after),
    )
    db.add(entry)
    return entry


def list_entries(
    db: Session,
    page: int,
    page_size: int,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor_id: int | None = None,
) -> tuple[list[AuditLog], int]:
    """Newest first. Read-only: there is no function that edits or deletes entries."""
    query = select(AuditLog).order_by(AuditLog.id.desc())
    if action:
        query = query.where(AuditLog.action == action)
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        query = query.where(AuditLog.entity_id == entity_id)
    if actor_id is not None:
        query = query.where(AuditLog.actor_id == actor_id)
    return paginate(db, query, page, page_size)
