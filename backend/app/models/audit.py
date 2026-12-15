from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, utcnow


class AuditLog(Base):
    """One row per change to data: who, what, which record, before/after, when.

    Rows are written in the SAME transaction as the change (so a rollback removes
    both). The database itself blocks UPDATE and DELETE on this table (triggers in
    the migration), and the API has no endpoint that could try.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # NULL actor = the system itself (create_admin script, email worker).
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)
    action: Mapped[str] = mapped_column(String(60))  # e.g. "user.role_changed"
    entity_type: Mapped[str] = mapped_column(String(40))  # e.g. "user", "loan"
    entity_id: Mapped[int | None] = mapped_column(default=None)
    before: Mapped[dict | None] = mapped_column(JSON, default=None)
    after: Mapped[dict | None] = mapped_column(JSON, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
