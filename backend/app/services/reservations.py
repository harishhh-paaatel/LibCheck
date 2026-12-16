"""Reservations and holds.

A member reserves a book. If a copy is on the shelf it is held for them at once; otherwise
they join the queue and get the next copy that comes back. A held copy must be collected
(the librarian confirms by issuing it) within `hold_hours`, or it goes to the next person,
or back to the catalogue.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import Conflict, Forbidden, NotFound
from app.models.base import utcnow
from app.models.catalogue import Book, Copy
from app.models.loan import Loan
from app.models.reservation import Reservation
from app.models.user import User
from app.services import audit, fines
from app.services import email as outbox
from app.services.common import paginate
from app.settings import Settings

ACTIVE = ("queued", "ready")


def snapshot(r: Reservation) -> dict:
    return {
        "id": r.id,
        "book_id": r.book_id,
        "user_id": r.user_id,
        "status": r.status,
        "held_copy_id": r.held_copy_id,
        "hold_expires_at": r.hold_expires_at.isoformat() if r.hold_expires_at else None,
    }


def has_waiting(db: Session, book_id: int) -> bool:
    """Is anyone queued for this book? (Used to refuse renewals.)"""
    return (
        db.scalar(
            select(Reservation.id)
            .where(Reservation.book_id == book_id, Reservation.status == "queued")
            .limit(1)
        )
        is not None
    )


def active_for_user(db: Session, user_id: int, book_id: int) -> Reservation | None:
    return db.scalar(
        select(Reservation).where(
            Reservation.user_id == user_id,
            Reservation.book_id == book_id,
            Reservation.status.in_(ACTIVE),
        )
    )


# ---------------------------------------------------------------- the queue


def _hold(
    db: Session,
    settings: Settings,
    actor_id: int | None,
    reservation: Reservation,
    copy: Copy,
    now: datetime,
) -> None:
    """Keep this copy for this reservation for `hold_hours`. No commit here."""
    before = snapshot(reservation)
    reservation.status = "ready"
    reservation.held_copy = copy
    reservation.hold_expires_at = now + timedelta(hours=settings.hold_hours)
    copy.status = "on_hold"
    db.flush()
    audit.record(
        db, actor_id=actor_id, action="reservation.ready", entity_type="reservation",
        entity_id=reservation.id, before=before, after=snapshot(reservation),
    )  # fmt: skip
    outbox.queue_reservation_ready(
        db, reservation.user, reservation.book.title, reservation.id, reservation.hold_expires_at
    )


def release_copy(
    db: Session, settings: Settings, actor_id: int | None, copy: Copy, now: datetime
) -> Reservation | None:
    """A copy just became free. Hold it for the FIRST person in the queue (oldest
    reservation, first come first served); with no queue it goes back to the catalogue as
    available. Runs inside the caller's transaction (no commit here)."""
    first = db.scalar(
        select(Reservation)
        .where(Reservation.book_id == copy.book_id, Reservation.status == "queued")
        .order_by(Reservation.id)
        .limit(1)
    )
    if first is None:
        copy.status = "available"
        return None
    _hold(db, settings, actor_id, first, copy, now)
    return first


def expire_holds(db: Session, settings: Settings, now: datetime, book_id: int | None = None) -> int:
    """Holds that were not collected in time expire; the copy goes to the next person in
    the queue (a new hold) or back to the catalogue. Returns how many expired.
    No commit here: the caller decides (see sweep_expired_holds)."""
    query = (
        select(Reservation)
        .where(Reservation.status == "ready", Reservation.hold_expires_at <= now)
        .order_by(Reservation.id)
    )
    if book_id is not None:
        query = query.where(Reservation.book_id == book_id)
    expired = list(db.scalars(query))
    for reservation in expired:
        before = snapshot(reservation)
        copy = db.get(Copy, reservation.held_copy_id)
        reservation.status = "expired"
        db.flush()
        audit.record(
            db, actor_id=None, action="reservation.expired", entity_type="reservation",
            entity_id=reservation.id, before=before, after=snapshot(reservation),
        )  # fmt: skip
        release_copy(db, settings, None, copy, now)
    return len(expired)


def sweep_expired_holds(db: Session, settings: Settings, now: datetime | None = None) -> int:
    """One transaction: expire every overdue hold. Used by the worker command."""
    count = expire_holds(db, settings, now or utcnow())
    db.commit()
    return count


def fulfil_for_borrow(
    db: Session, settings: Settings, actor_id: int, borrower: User, copy: Copy, now: datetime
) -> None:
    """The borrower is taking a copy of a book they reserved: mark that reservation
    fulfilled (same transaction as the loan). If it was holding a DIFFERENT copy, free it."""
    reservation = active_for_user(db, borrower.id, copy.book_id)
    if reservation is None:
        return
    before = snapshot(reservation)
    other_held = db.get(Copy, reservation.held_copy_id) if reservation.status == "ready" else None
    reservation.status = "fulfilled"
    db.flush()
    audit.record(
        db, actor_id=actor_id, action="reservation.fulfilled", entity_type="reservation",
        entity_id=reservation.id, before=before, after=snapshot(reservation),
    )  # fmt: skip
    if other_held is not None and other_held.id != copy.id:
        release_copy(db, settings, actor_id, other_held, now)


def held_reservation(db: Session, copy: Copy) -> Reservation | None:
    return db.scalar(
        select(Reservation).where(
            Reservation.held_copy_id == copy.id, Reservation.status == "ready"
        )
    )


# ---------------------------------------------------------- member actions


def reserve(
    db: Session, settings: Settings, user: User, book_id: int, now: datetime | None = None
) -> Reservation:
    now = now or utcnow()
    book = db.get(Book, book_id)
    if book is None:
        raise NotFound("Book not found.", "book_not_found")
    if expire_holds(db, settings, now, book_id=book.id):
        db.commit()  # the sweep is real, finished work: keep it whatever happens next
    if active_for_user(db, user.id, book.id) is not None:
        raise Conflict("You already have an active reservation for this book.", "already_reserved")
    _check_member_may_reserve(db, settings, user)
    reservation = Reservation(book_id=book.id, user_id=user.id, created_at=now)
    db.add(reservation)
    try:
        db.flush()
    except IntegrityError as exc:  # backstop: the partial unique index
        db.rollback()
        raise Conflict(
            "You already have an active reservation for this book.", "already_reserved"
        ) from exc
    audit.record(
        db, actor_id=user.id, action="reservation.created", entity_type="reservation",
        entity_id=reservation.id, after=snapshot(reservation),
    )  # fmt: skip
    copy = db.scalar(
        select(Copy)
        .where(Copy.book_id == book.id, Copy.status == "available")
        .order_by(Copy.id)
        .limit(1)
    )
    if copy is not None:  # on the shelf: hold it straight away
        _hold(db, settings, user.id, reservation, copy, now)
    db.commit()
    db.refresh(reservation)
    return reservation


def _check_member_may_reserve(db: Session, settings: Settings, user: User) -> None:
    """The same limits as borrowing, so nobody can lock up copies they could not take."""
    loans = db.scalar(
        select(func.count(Loan.id)).where(Loan.user_id == user.id, Loan.returned_at.is_(None))
    )
    waiting = db.scalar(
        select(func.count(Reservation.id)).where(
            Reservation.user_id == user.id, Reservation.status.in_(ACTIVE)
        )
    )
    if loans + waiting >= settings.max_active_loans:
        raise Conflict(
            f"Loans and reservations together cannot exceed {settings.max_active_loans}.",
            "reservation_limit_reached",
        )
    if fines.total_owed_paise(db, user.id) > settings.borrow_block_over_paise:
        raise Conflict("Please pay your fines before reserving.", "fines_block_borrowing")


def get_reservation(db: Session, reservation_id: int, viewer: User) -> Reservation:
    reservation = db.get(Reservation, reservation_id)
    if reservation is None or (viewer.role == "member" and reservation.user_id != viewer.id):
        raise NotFound("Reservation not found.", "reservation_not_found")
    return reservation


def cancel(
    db: Session, settings: Settings, actor: User, reservation_id: int, now: datetime | None = None
) -> Reservation:
    now = now or utcnow()
    reservation = get_reservation(db, reservation_id, actor)  # members: own only
    if reservation.status not in ACTIVE:
        raise Conflict("This reservation is already closed.", "reservation_closed")
    before = snapshot(reservation)
    held = db.get(Copy, reservation.held_copy_id) if reservation.status == "ready" else None
    reservation.status = "cancelled"
    db.flush()
    audit.record(
        db, actor_id=actor.id, action="reservation.cancelled", entity_type="reservation",
        entity_id=reservation.id, before=before, after=snapshot(reservation),
    )  # fmt: skip
    if held is not None:
        release_copy(db, settings, actor.id, held, now)  # pass the copy on
    db.commit()
    db.refresh(reservation)
    return reservation


def list_reservations(
    db: Session,
    viewer: User,
    page: int,
    page_size: int,
    user_id: int | None = None,
    book_id: int | None = None,
    status: str | None = None,
):
    query = select(Reservation).order_by(Reservation.id.desc())
    if viewer.role == "member":
        if user_id is not None and user_id != viewer.id:
            raise Forbidden("You can only see your own reservations.", "forbidden")
        query = query.where(Reservation.user_id == viewer.id)
    elif user_id is not None:
        query = query.where(Reservation.user_id == user_id)
    if book_id is not None:
        query = query.where(Reservation.book_id == book_id)
    if status == "active":
        query = query.where(Reservation.status.in_(ACTIVE))
    elif status:
        query = query.where(Reservation.status == status)
    return paginate(db, query, page, page_size)
