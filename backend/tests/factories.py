"""Helpers that put test data in the database through the real services."""

from types import SimpleNamespace

from app.schemas.catalogue import BookCreate
from app.services import catalogue


def seed_catalogue(app, actor, barcode="BC-0001", isbn="9780000000001", title="Seed Book"):
    """One category, one author, one book, one available copy. Returns their ids."""
    with app.state.db.write_session() as db:
        category = catalogue.create_category(db, actor, f"Category {isbn}")
        author = catalogue.create_author(db, actor, f"Author {isbn}")
        book = catalogue.create_book(
            db, actor,
            BookCreate(
                isbn=isbn, title=title, category_id=category.id, author_ids=[author.id]
            ),
        )  # fmt: skip
        copy = catalogue.add_copy(db, app.state.settings, actor, book.id, barcode)
        return SimpleNamespace(
            category_id=category.id, author_id=author.id, book_id=book.id,
            copy_id=copy.id, barcode=barcode,
        )  # fmt: skip


def make_loan(app, actor, user, barcode, now=None):
    """Lend a copy through the real service. Returns the loan id."""
    from app.services import loans

    with app.state.db.write_session() as db:
        return loans.borrow(db, app.state.settings, actor, user.id, barcode, now=now).id


_barcodes = iter(range(1000, 100000))


def make_fine(app, actor, user, book_id, days_late=3):
    """Lend a new copy and return it `days_late` days after its due date.
    Returns (loan_id, fine_id or None)."""
    from datetime import timedelta

    from sqlalchemy import select

    from app.models.base import utcnow
    from app.models.fine import Fine
    from app.services import catalogue, loans

    settings = app.state.settings
    now = utcnow()
    with app.state.db.write_session() as db:
        barcode = f"FN-{next(_barcodes)}"
        catalogue.add_copy(db, app.state.settings, actor, book_id, barcode)
        borrowed = now - timedelta(days=settings.loan_days + days_late)
        loan = loans.borrow(db, settings, actor, user.id, barcode, now=borrowed)
        loans.return_loan(db, settings, actor, loan.id, now=now)
        fine = db.scalar(select(Fine).where(Fine.loan_id == loan.id))
        return loan.id, (fine.id if fine else None)


def expire_hold(app, reservation_id):
    """Pretend the 3-day hold ran out (tests cannot wait 3 days)."""
    from datetime import timedelta

    from sqlalchemy import text

    from app.models.base import utcnow

    past = (utcnow() - timedelta(hours=1)).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")
    with app.state.db.write_session() as db:
        db.execute(
            text("UPDATE reservations SET hold_expires_at = :t WHERE id = :i"),
            {"t": past, "i": reservation_id},
        )
        db.commit()


def make_reservation(app, user, book_id):
    """Queue `user` for the book through the real service. Returns the reservation id."""
    from app.services import reservations

    with app.state.db.write_session() as db:
        return reservations.reserve(db, app.state.settings, user, book_id).id


def make_empty_book(app, actor, seeded, isbn="9780000000888"):
    """A book with no copies at all (so it can be reserved). Returns the book id."""
    with app.state.db.write_session() as db:
        return catalogue.create_book(
            db, actor,
            BookCreate(
                isbn=isbn, title="Empty Shelf", category_id=seeded.category_id,
                author_ids=[seeded.author_id],
            ),
        ).id  # fmt: skip
