"""Fines and payments. Money is always integer paise."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import Conflict, Forbidden, NotFound
from app.models.base import utcnow
from app.models.fine import Fine, FinePayment
from app.models.loan import Loan
from app.models.user import User
from app.services import audit
from app.services import email as outbox
from app.services.common import paginate
from app.services.fine_rules import calculate_fine_paise
from app.settings import Settings


def fine_snapshot(fine: Fine) -> dict:
    return {
        "id": fine.id,
        "loan_id": fine.loan_id,
        "user_id": fine.user_id,
        "amount_paise": fine.amount_paise,
        "waived_paise": fine.waived_paise,
        "paid_paise": fine.paid_paise,
        "owed_paise": fine.owed_paise,
    }


def total_owed_paise(db: Session, user_id: int) -> int:
    """What this user still owes across all fines, calculated in SQL."""
    paid = (
        select(func.coalesce(func.sum(FinePayment.amount_paise), 0))
        .where(FinePayment.fine_id == Fine.id)
        .correlate(Fine)
        .scalar_subquery()
    )
    owed = db.scalar(
        select(func.coalesce(func.sum(Fine.amount_paise - Fine.waived_paise - paid), 0)).where(
            Fine.user_id == user_id
        )
    )
    return int(owed)


def create_fine_if_late(
    db: Session, settings: Settings, actor: User, loan: Loan, now: datetime
) -> Fine | None:
    """Called from inside the return transaction. No fine row if the return is on time."""
    amount = calculate_fine_paise(
        loan.due_at, now, settings.fine_per_day_paise, settings.fine_cap_paise
    )
    if amount <= 0:
        return None
    fine = Fine(loan_id=loan.id, user_id=loan.user_id, amount_paise=amount, created_at=now)
    db.add(fine)
    db.flush()
    db.refresh(fine)
    audit.record(
        db, actor_id=actor.id, action="fine.created", entity_type="fine",
        entity_id=fine.id, after=fine_snapshot(fine),
    )  # fmt: skip
    outbox.queue_fine_created(db, loan.user, loan.copy.book.title, fine.id, fine.amount_paise)
    return fine


def get_fine(db: Session, fine_id: int, viewer: User) -> Fine:
    fine = db.get(Fine, fine_id)
    if fine is None or (viewer.role == "member" and fine.user_id != viewer.id):
        raise NotFound("Fine not found.", "fine_not_found")
    return fine


def list_fines(
    db: Session,
    viewer: User,
    page: int,
    page_size: int,
    user_id: int | None = None,
    status: str | None = None,
):
    query = select(Fine).order_by(Fine.id.desc())
    if viewer.role == "member":
        if user_id is not None and user_id != viewer.id:
            raise Forbidden("You can only see your own fines.", "forbidden")
        query = query.where(Fine.user_id == viewer.id)
    elif user_id is not None:
        query = query.where(Fine.user_id == user_id)
    if status == "open":
        query = query.where(Fine.amount_paise - Fine.waived_paise - Fine.paid_paise > 0)
    elif status == "settled":
        query = query.where(Fine.amount_paise - Fine.waived_paise - Fine.paid_paise == 0)
    return paginate(db, query, page, page_size)


def record_payment(
    db: Session, actor: User, fine_id: int, amount_paise: int, now: datetime | None = None
) -> Fine:
    """Staff records a payment (cash at the desk). Part payments are fine; paying more
    than is still owed is not. The check and the insert are in one write transaction."""
    fine = db.get(Fine, fine_id)
    if fine is None:
        raise NotFound("Fine not found.", "fine_not_found")
    before = fine_snapshot(fine)
    if amount_paise > fine.owed_paise:
        raise Conflict(
            f"Payment of {amount_paise} paise is more than the {fine.owed_paise} paise still owed.",
            "overpayment",
        )
    db.add(
        FinePayment(
            fine_id=fine.id,
            amount_paise=amount_paise,
            paid_at=now or utcnow(),
            received_by_id=actor.id,
        )
    )
    db.flush()
    db.refresh(fine)
    audit.record(
        db, actor_id=actor.id, action="fine.payment_recorded", entity_type="fine",
        entity_id=fine.id, before=before,
        after={**fine_snapshot(fine), "payment_paise": amount_paise},
    )  # fmt: skip
    db.commit()
    db.refresh(fine)
    return fine


def waive(db: Session, actor: User, fine_id: int, now: datetime | None = None) -> Fine:
    """Admin waives the WHOLE remaining balance (no partial waiving)."""
    fine = db.get(Fine, fine_id)
    if fine is None:
        raise NotFound("Fine not found.", "fine_not_found")
    owed = fine.owed_paise
    if owed <= 0:
        raise Conflict("Nothing is owed on this fine.", "fine_settled")
    before = fine_snapshot(fine)
    fine.waived_paise += owed
    fine.waived_by_id = actor.id
    fine.waived_at = now or utcnow()
    db.flush()
    db.refresh(fine)
    audit.record(
        db, actor_id=actor.id, action="fine.waived", entity_type="fine",
        entity_id=fine.id, before=before, after=fine_snapshot(fine),
    )  # fmt: skip
    db.commit()
    db.refresh(fine)
    return fine
