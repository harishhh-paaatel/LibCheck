from datetime import datetime

from sqlalchemy import CheckConstraint, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, utcnow

EMAIL_KINDS = ("loan_issued", "due_soon", "overdue", "fine_created", "reservation_ready")


class EmailOutbox(Base):
    """The outbox pattern: an action saves an email ROW (in its own transaction); a separate
    worker sends it later. A slow or broken mail server can never break a loan or return."""

    __tablename__ = "email_outbox"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('loan_issued', 'due_soon', 'overdue', 'fine_created', 'reservation_ready')",
            name="kind_valid",
        ),
        CheckConstraint("status IN ('pending', 'sent', 'failed')", name="status_valid"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_email_outbox_status_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    to_email: Mapped[str] = mapped_column(String(254))
    kind: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    # Same key = same email. The UNIQUE constraint is what guarantees a reminder is never
    # queued (and so never sent) twice.
    dedupe_key: Mapped[str] = mapped_column(String(120), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
