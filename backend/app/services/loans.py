"""Borrow, return and renew. Each public function is ONE transaction:
everything is saved together by the final db.commit(), or (on any error) nothing is.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import Conflict, Forbidden, NotFound
from app.models.base import utcnow
from app.models.catalogue import Copy
from app.models.loan import Loan
from app.models.user import User
from app.services import audit, fines, reservations
from app.services import email as outbox
from app.services.common import paginate
from app.settings import Settings


def loan_snapshot(loan: Loan) -> dict:
    return {
        "id": loan.id,
        "copy_id": loan.copy_id,
        "user_id": loan.user_id,
        "borrowed_at": loan.borrowed_at.isoformat(),
        "due_at": loan.due_at.isoformat(),
        "returned_at": loan.returned_at.isoformat() if loan.returned_at else None,
        "renewals_count": loan.renewals_count,
    }


def active_loan_count(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count(Loan.id)).where(Loan.user_id == user_id, Loan.returned_at.is_(None))
    )


# ------------------------------------------------------------------ reading


def get_loan(db: Session, loan_id: int, viewer: User) -> Loan:
    """Staff can see any loan. A member only their own: for others we answer 404, so
    the API does not even confirm that the loan exists."""
    loan = db.get(Loan, loan_id)
    if loan is None or (viewer.role == "member" and loan.user_id != viewer.id):
        raise NotFound("Loan not found.", "loan_not_found")
    return loan


def list_loans(
    db: Session,
    viewer: User,
    page: int,
    page_size: int,
    user_id: int | None = None,
    barcode: str | None = None,
    status: str | None = None,
    now: datetime | None = None,
):
    now = now or utcnow()
    query = select(Loan).order_by(Loan.id.desc())
    if viewer.role == "member":
        if user_id is not None and user_id != viewer.id:
            raise Forbidden("You can only see your own loans.", "forbidden")
        query = query.where(Loan.user_id == viewer.id)  # always, whatever was asked
    elif user_id is not None:
        query = query.where(Loan.user_id == user_id)
    if barcode:
        query = query.where(Loan.copy_id.in_(select(Copy.id).where(Copy.barcode == barcode)))
    if status == "active":
        query = query.where(Loan.returned_at.is_(None))
    elif status == "returned":
        query = query.where(Loan.returned_at.is_not(None))
    elif status == "overdue":
        query = query.where(Loan.returned_at.is_(None), Loan.due_at < now)
    return paginate(db, query, page, page_size)


# ------------------------------------------------------------------- borrow


def borrow(
    db: Session,
    settings: Settings,
    actor: User,
    user_id: int,
    barcode: str,
    now: datetime | None = None,
) -> Loan:
    now = now or utcnow()
    borrower = db.get(User, user_id)
    if borrower is None:
        raise NotFound("User not found.", "user_not_found")
    if not borrower.is_active:
        raise Conflict("This account is disabled.", "user_disabled")
    copy = db.scalar(select(Copy).where(Copy.barcode == barcode))
    if copy is None:
        raise NotFound("No copy has this barcode.", "copy_not_found")

    # These checks and the insert below happen inside one BEGIN IMMEDIATE transaction,
    # so no other request can borrow this copy (or use up this member's limit) in between.
    if active_loan_count(db, borrower.id) >= settings.max_active_loans:
        raise Conflict(
            f"A member can have at most {settings.max_active_loans} active loans.",
            "loan_limit_reached",
        )
    if reservations.expire_holds(db, settings, now, book_id=copy.book_id):
        db.commit()  # finished maintenance work: keep it even if this borrow is refused
        db.refresh(copy)
    owed = fines.total_owed_paise(db, borrower.id)
    if owed > settings.borrow_block_over_paise:  # owing MORE than Rs 100 blocks borrowing
        raise Conflict(
            f"This member owes {owed} paise in fines. Fines over "
            f"{settings.borrow_block_over_paise} paise must be paid before borrowing.",
            "fines_block_borrowing",
        )
    _check_copy_can_be_borrowed(db, copy, borrower)  # allows a held copy for its holder only

    loan = Loan(
        copy_id=copy.id,
        user_id=borrower.id,
        borrowed_at=now,
        due_at=now + timedelta(days=settings.loan_days),
    )
    copy.status = "on_loan"
    db.add(loan)
    try:
        db.flush()
    except IntegrityError as exc:  # backstop: the partial unique index caught a double loan
        db.rollback()
        raise Conflict("This copy is already on loan.", "copy_not_available") from exc
    reservations.fulfil_for_borrow(db, settings, actor.id, borrower, copy, now)
    outbox.queue_loan_issued(db, borrower, copy.book.title, loan.id, loan.due_at)
    audit.record(
        db, actor_id=actor.id, action="loan.issued", entity_type="loan",
        entity_id=loan.id, after=loan_snapshot(loan),
    )  # fmt: skip
    db.commit()
    return loan


def _check_copy_can_be_borrowed(db: Session, copy: Copy, borrower: User) -> None:
    if copy.status == "available":
        return
    if copy.status == "on_loan":
        raise Conflict("This copy is already on loan.", "copy_not_available")
    if copy.status == "on_hold":
        reservation = reservations.held_reservation(db, copy)
        if reservation is not None and reservation.user_id == borrower.id:
            return  # the hold is theirs
        raise Conflict("This copy is being held for another member.", "copy_on_hold")
    raise Conflict("This copy has been withdrawn.", "copy_withdrawn")


# ------------------------------------------------------------------- return


def return_loan(
    db: Session, settings: Settings, actor: User, loan_id: int, now: datetime | None = None
) -> Loan:
    now = now or utcnow()
    loan = db.get(Loan, loan_id)
    if loan is None:
        raise NotFound("Loan not found.", "loan_not_found")
    if loan.returned_at is not None:
        raise Conflict("This loan was already returned.", "loan_already_returned")

    before = loan_snapshot(loan)
    loan.returned_at = now  # 1. close the loan
    fine = fines.create_fine_if_late(db, settings, actor, loan, now)  # 2. fine, only if late
    held_for = reservations.release_copy(db, settings, actor.id, loan.copy, now)  # 3. free or hold
    db.flush()
    audit.record(  # 4. audit
        db, actor_id=actor.id, action="loan.returned", entity_type="loan",
        entity_id=loan.id, before=before,
        after={
            **loan_snapshot(loan),
            "fine_paise": fine.amount_paise if fine else 0,
            "held_for_reservation_id": held_for.id if held_for else None,
        },
    )  # fmt: skip
    db.commit()  # 5. everything above is saved together, or not at all
    db.refresh(loan)
    return loan


# -------------------------------------------------------------------- renew


def renew(
    db: Session, settings: Settings, actor: User, loan_id: int, now: datetime | None = None
) -> Loan:
    now = now or utcnow()
    loan = get_loan(db, loan_id, actor)  # a member can only reach their own loan
    if loan.returned_at is not None:
        raise Conflict("This loan was already returned.", "loan_already_returned")
    if loan.renewals_count >= settings.max_renewals:
        raise Conflict(
            f"A loan can be renewed at most {settings.max_renewals} times.", "renewal_limit_reached"
        )
    if loan.due_at < now:
        raise Conflict("An overdue loan cannot be renewed. Please return it.", "loan_overdue")

    if reservations.has_waiting(db, loan.copy.book_id):
        raise Conflict(
            "Another member is waiting for this book, so it cannot be renewed.",
            "reservation_waiting",
        )

    before = loan_snapshot(loan)
    loan.due_at = loan.due_at + timedelta(days=settings.loan_days)
    loan.renewals_count += 1
    audit.record(
        db, actor_id=actor.id, action="loan.renewed", entity_type="loan",
        entity_id=loan.id, before=before, after=loan_snapshot(loan),
    )  # fmt: skip
    db.commit()
    return loan
