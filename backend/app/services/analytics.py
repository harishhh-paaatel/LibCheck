"""Dashboard numbers. Everything is counted and summed by the database (SQL GROUP BY),
never by loading rows into Python."""

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.base import utcnow
from app.models.catalogue import Book, Category, Copy
from app.models.fine import Fine, FinePayment
from app.models.loan import Loan


def top_books(db: Session, limit: int) -> list[dict]:
    """Most borrowed titles (all time), most first."""
    count = func.count(Loan.id).label("loan_count")
    query = (
        select(Book.id, Book.title, count)
        .select_from(Loan)
        .join(Copy, Copy.id == Loan.copy_id)
        .join(Book, Book.id == Copy.book_id)
        .group_by(Book.id, Book.title)
        .order_by(count.desc(), Book.title)
        .limit(limit)
    )
    return [{"book_id": i, "title": t, "loan_count": n} for i, t, n in db.execute(query)]


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def loans_per_week(db: Session, weeks: int, now: datetime | None = None) -> list[dict]:
    """Loans issued per week (weeks start Monday, UTC), oldest first, including empty weeks."""
    now = now or utcnow()
    first = _monday(now.date()) - timedelta(weeks=weeks - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=now.tzinfo)
    # SQLite: 'weekday 0' jumps forward to Sunday, '-6 days' then gives that week's Monday.
    week = func.date(Loan.borrowed_at, "weekday 0", "-6 days")
    counted = dict(
        db.execute(
            select(week, func.count(Loan.id)).where(Loan.borrowed_at >= since).group_by(week)
        ).all()
    )
    days = [first + timedelta(weeks=n) for n in range(weeks)]
    return [{"week_start": d, "loan_count": counted.get(d.isoformat(), 0)} for d in days]


def loan_status(db: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    active = db.scalar(select(func.count(Loan.id)).where(Loan.returned_at.is_(None)))
    overdue = db.scalar(
        select(func.count(Loan.id)).where(Loan.returned_at.is_(None), Loan.due_at < now)
    )
    returned = db.scalar(select(func.count(Loan.id)).where(Loan.returned_at.is_not(None)))
    return {"current": active, "overdue": overdue, "returned": returned}


def fines_summary(db: Session) -> dict:
    charged, waived = db.execute(
        select(
            func.coalesce(func.sum(Fine.amount_paise), 0),
            func.coalesce(func.sum(Fine.waived_paise), 0),
        )
    ).one()
    paid = db.scalar(select(func.coalesce(func.sum(FinePayment.amount_paise), 0)))
    return {
        "charged_paise": charged,
        "paid_paise": paid,
        "waived_paise": waived,
        "owed_paise": charged - paid - waived,
    }


def category_usage(db: Session) -> list[dict]:
    """Every category with its number of titles and loans (zero included)."""
    loans = func.count(Loan.id).label("loan_count")
    query = (
        select(Category.id, Category.name, func.count(func.distinct(Book.id)), loans)
        .select_from(Category)
        .outerjoin(Book, Book.category_id == Category.id)
        .outerjoin(Copy, Copy.book_id == Book.id)
        .outerjoin(Loan, Loan.copy_id == Copy.id)
        .group_by(Category.id, Category.name)
        .order_by(loans.desc(), Category.name)
    )
    return [
        {"category_id": i, "name": n, "book_count": b, "loan_count": total}
        for i, n, b, total in db.execute(query)
    ]
