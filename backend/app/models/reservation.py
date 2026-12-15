from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, func, select, text
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utcnow
from app.models.catalogue import Book, Copy
from app.models.user import User

RESERVATION_STATUSES = ("queued", "ready", "fulfilled", "cancelled", "expired")


class Reservation(Base):
    """A member's place in the queue for a book (not for one specific copy).

    queued    - waiting for a copy to come back
    ready     - a copy is being HELD for them until hold_expires_at
    fulfilled - they borrowed it
    cancelled - they (or staff) cancelled
    expired   - they did not collect the held copy in time
    """

    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'ready', 'fulfilled', 'cancelled', 'expired')",
            name="status_valid",
        ),
        CheckConstraint(
            "status != 'ready' OR (held_copy_id IS NOT NULL AND hold_expires_at IS NOT NULL)",
            name="ready_has_hold",
        ),
        # One ACTIVE reservation per member per book.
        Index(
            "uq_reservations_one_active_per_member_book",
            "book_id",
            "user_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'ready')"),
        ),
        # A copy can be held for only one reservation at a time.
        Index(
            "uq_reservations_one_ready_per_copy",
            "held_copy_id",
            unique=True,
            sqlite_where=text("status = 'ready'"),
        ),
        Index("ix_reservations_book_id_status", "book_id", "status"),
        Index("ix_reservations_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(default="queued", server_default="queued")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    held_copy_id: Mapped[int | None] = mapped_column(ForeignKey("copies.id"), default=None)
    hold_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    book: Mapped[Book] = relationship(lazy="joined")
    user: Mapped[User] = relationship(lazy="joined")
    held_copy: Mapped[Copy | None] = relationship(lazy="joined")


_other = Reservation.__table__.alias("other")
# 1 = first in line. Only meaningful while the reservation is queued or ready.
Reservation.queue_position = column_property(
    select(func.count(_other.c.id))
    .where(
        _other.c.book_id == Reservation.book_id,
        _other.c.status.in_(("queued", "ready")),
        _other.c.id <= Reservation.id,
    )
    .correlate_except(_other)
    .scalar_subquery()
)
