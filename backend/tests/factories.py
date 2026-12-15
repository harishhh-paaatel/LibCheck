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
        copy = catalogue.add_copy(db, actor, book.id, barcode)
        return SimpleNamespace(
            category_id=category.id, author_id=author.id, book_id=book.id,
            copy_id=copy.id, barcode=barcode,
        )  # fmt: skip


def make_loan(app, actor, user, barcode, now=None):
    """Lend a copy through the real service. Returns the loan id."""
    from app.services import loans

    with app.state.db.write_session() as db:
        return loans.borrow(db, app.state.settings, actor, user.id, barcode, now=now).id
