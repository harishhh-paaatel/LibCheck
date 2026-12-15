from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utcnow
from app.models.catalogue import Copy
from app.models.user import User


class Loan(Base):
    """One copy lent to one user. returned_at is NULL while the loan is active."""

    __tablename__ = "loans"
    __table_args__ = (
        # The database itself guarantees a copy can have only ONE active loan.
        # (Partial unique index: it only covers rows where returned_at IS NULL.)
        Index(
            "uq_loans_one_active_per_copy",
            "copy_id",
            unique=True,
            sqlite_where=text("returned_at IS NULL"),
        ),
        Index("ix_loans_user_id_returned_at", "user_id", "returned_at"),
        # 2 = settings.max_renewals; the app enforces the setting, the DB is the backstop.
        CheckConstraint("renewals_count BETWEEN 0 AND 2", name="renewals_range"),
        CheckConstraint("due_at > borrowed_at", name="due_after_borrowed"),
        CheckConstraint(
            "returned_at IS NULL OR returned_at >= borrowed_at", name="returned_after_borrowed"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    copy_id: Mapped[int] = mapped_column(ForeignKey("copies.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    borrowed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    returned_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    renewals_count: Mapped[int] = mapped_column(default=0, server_default=text("0"))

    copy: Mapped[Copy] = relationship(lazy="joined")
    user: Mapped[User] = relationship(lazy="joined")
