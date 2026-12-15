"""Books, authors, categories and copies: rules and transactions."""

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.errors import Conflict, NotFound
from app.models.base import utcnow
from app.models.catalogue import Author, Book, BookAuthor, Category, Copy
from app.models.reservation import Reservation
from app.models.user import User
from app.services import audit, reservations, search
from app.services.common import like_pattern, paginate
from app.settings import Settings

# ---------------------------------------------------------------- snapshots


def book_snapshot(book: Book) -> dict:
    return {
        "id": book.id,
        "isbn": book.isbn,
        "title": book.title,
        "description": book.description,
        "published_year": book.published_year,
        "category_id": book.category_id,
        "author_ids": sorted(a.id for a in book.authors),
    }


def copy_snapshot(copy: Copy) -> dict:
    return {"id": copy.id, "barcode": copy.barcode, "book_id": copy.book_id, "status": copy.status}


# ------------------------------------------------------ authors, categories


def list_authors(db: Session, page: int, page_size: int, q: str | None = None):
    query = select(Author).order_by(Author.name)
    if q:
        query = query.where(Author.name.like(like_pattern(q), escape="\\"))
    return paginate(db, query, page, page_size)


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)))


def _name_taken(db: Session, model, name: str) -> bool:
    return db.scalar(select(model.id).where(func.lower(model.name) == name.lower())) is not None


def create_author(db: Session, actor: User, name: str) -> Author:
    if _name_taken(db, Author, name):
        raise Conflict("An author with this name already exists.", "author_exists")
    author = Author(name=name)
    db.add(author)
    db.flush()
    audit.record(
        db, actor_id=actor.id, action="author.created", entity_type="author",
        entity_id=author.id, after={"id": author.id, "name": author.name},
    )  # fmt: skip
    db.commit()
    return author


def create_category(db: Session, actor: User, name: str) -> Category:
    if _name_taken(db, Category, name):
        raise Conflict("A category with this name already exists.", "category_exists")
    category = Category(name=name)
    db.add(category)
    db.flush()
    audit.record(
        db, actor_id=actor.id, action="category.created", entity_type="category",
        entity_id=category.id, after={"id": category.id, "name": category.name},
    )  # fmt: skip
    db.commit()
    return category


# -------------------------------------------------------------------- books


def get_book(db: Session, book_id: int) -> Book:
    book = db.get(Book, book_id)
    if book is None:
        raise NotFound("Book not found.", "book_not_found")
    return book


def list_books(
    db: Session,
    settings: Settings,
    page: int,
    page_size: int,
    category_id: int | None = None,
    author_id: int | None = None,
    available: bool | None = None,
    q: str | None = None,
):
    """Returns (books, total, search_mode). search_mode is "fts", "fuzzy" or None."""
    query = select(Book)
    mode = None
    q = (q or "").strip()
    if q:
        ids = search.fts_ranked_ids(db, settings, q)
        mode = "fts"
        if not ids:  # FTS found nothing: fall back to similarity (typo tolerance)
            ids = search.fuzzy_ranked_ids(db, settings, q)
            mode = "fuzzy"
        query = query.where(Book.id.in_(ids))
        if ids:  # keep the ranking order
            query = query.order_by(
                case({book_id: i for i, book_id in enumerate(ids)}, value=Book.id)
            )
    else:
        query = query.order_by(Book.title, Book.id)
    if category_id is not None:
        query = query.where(Book.category_id == category_id)
    if author_id is not None:
        query = query.where(
            Book.id.in_(select(BookAuthor.book_id).where(BookAuthor.author_id == author_id))
        )
    if available is True:
        query = query.where(Book.available_copies > 0)
    elif available is False:
        query = query.where(Book.available_copies == 0)
    items, total = paginate(db, query, page, page_size)
    return items, total, mode


def _load_authors(db: Session, author_ids: list[int]) -> list[Author]:
    ids = set(author_ids)
    authors = list(db.scalars(select(Author).where(Author.id.in_(ids))))
    if len(authors) != len(ids):
        raise NotFound("One or more authors do not exist.", "author_not_found")
    return authors


def _check_category(db: Session, category_id: int) -> None:
    if db.get(Category, category_id) is None:
        raise NotFound("Category not found.", "category_not_found")


def _check_isbn_free(db: Session, isbn: str, except_id: int | None = None) -> None:
    found = db.scalar(select(Book.id).where(Book.isbn == isbn))
    if found is not None and found != except_id:
        raise Conflict("A book with this ISBN already exists.", "isbn_exists")


def create_book(db: Session, actor: User, data) -> Book:
    _check_isbn_free(db, data.isbn)
    _check_category(db, data.category_id)
    authors = _load_authors(db, data.author_ids)
    book = Book(
        isbn=data.isbn,
        title=data.title,
        description=data.description,
        published_year=data.published_year,
        category_id=data.category_id,
    )
    book.authors = authors
    db.add(book)
    db.flush()
    search.reindex_book(db, book)  # same transaction as the book itself
    audit.record(
        db, actor_id=actor.id, action="book.created", entity_type="book",
        entity_id=book.id, after=book_snapshot(book),
    )  # fmt: skip
    db.commit()
    db.refresh(book)
    return book


def update_book(db: Session, actor: User, book_id: int, data) -> Book:
    book = get_book(db, book_id)
    before = book_snapshot(book)
    changes = data.model_dump(exclude_unset=True)
    if "isbn" in changes and changes["isbn"] is not None:
        _check_isbn_free(db, changes["isbn"], except_id=book.id)
        book.isbn = changes["isbn"]
    if changes.get("title") is not None:
        book.title = changes["title"].strip()
    if "description" in changes:
        book.description = changes["description"]
    if "published_year" in changes:
        book.published_year = changes["published_year"]
    if changes.get("category_id") is not None:
        _check_category(db, changes["category_id"])
        book.category_id = changes["category_id"]
    if changes.get("author_ids") is not None:
        book.authors = _load_authors(db, changes["author_ids"])
    db.flush()
    db.refresh(book)
    search.reindex_book(db, book)
    after = book_snapshot(book)
    if after != before:
        audit.record(
            db, actor_id=actor.id, action="book.updated", entity_type="book",
            entity_id=book.id, before=before, after=after,
        )  # fmt: skip
    db.commit()
    db.refresh(book)
    return book


def delete_book(db: Session, actor: User, book_id: int) -> None:
    """Only a book with NO history can be deleted. Otherwise: 409.

    Copies are never deleted (they are marked withdrawn), and every loan points at a
    copy, so "has any copy" also means "might have loans". History is never lost.
    """
    book = get_book(db, book_id)
    copies = db.scalar(select(func.count(Copy.id)).where(Copy.book_id == book.id))
    reserved = db.scalar(select(func.count(Reservation.id)).where(Reservation.book_id == book.id))
    if copies or reserved:
        raise Conflict(
            "This book has copies or reservations, so it has history. "
            "Withdraw its copies instead of deleting the book.",
            "book_has_history",
        )
    before = book_snapshot(book)
    search.remove_from_index(db, book.id)
    db.delete(book)  # the ORM also removes the book_authors link rows
    audit.record(
        db, actor_id=actor.id, action="book.deleted", entity_type="book",
        entity_id=book_id, before=before,
    )  # fmt: skip
    db.commit()


# ------------------------------------------------------------------- copies


def list_copies(db: Session, book_id: int) -> list[Copy]:
    get_book(db, book_id)
    return list(db.scalars(select(Copy).where(Copy.book_id == book_id).order_by(Copy.id)))


def get_copy(db: Session, copy_id: int) -> Copy:
    copy = db.get(Copy, copy_id)
    if copy is None:
        raise NotFound("Copy not found.", "copy_not_found")
    return copy


def get_copy_by_barcode(db: Session, barcode: str) -> Copy:
    copy = db.scalar(select(Copy).where(Copy.barcode == barcode))
    if copy is None:
        raise NotFound("No copy has this barcode.", "copy_not_found")
    return copy


def add_copy(
    db: Session, settings: Settings, actor: User, book_id: int, barcode: str, now=None
) -> Copy:
    book = get_book(db, book_id)
    if db.scalar(select(Copy.id).where(Copy.barcode == barcode)) is not None:
        raise Conflict("A copy with this barcode already exists.", "barcode_exists")
    copy = Copy(barcode=barcode, book_id=book.id, status="available")
    db.add(copy)
    db.flush()
    reservations.release_copy(db, settings, actor.id, copy, now or utcnow())  # held if queue
    audit.record(
        db, actor_id=actor.id, action="copy.created", entity_type="copy",
        entity_id=copy.id, after=copy_snapshot(copy),
    )  # fmt: skip
    db.commit()
    return copy


def set_copy_status(
    db: Session, settings: Settings, actor: User, copy_id: int, status: str, now=None
) -> Copy:
    copy = get_copy(db, copy_id)
    if copy.status in ("on_loan", "on_hold"):
        raise Conflict(
            f"This copy is {copy.status.replace('_', ' ')}. Return it or release the hold first.",
            "copy_in_use",
        )
    if copy.status != status:
        before = copy_snapshot(copy)
        copy.status = status
        if status == "available":  # a restored copy goes to the queue first, if there is one
            reservations.release_copy(db, settings, actor.id, copy, now or utcnow())
        audit.record(
            db, actor_id=actor.id,
            action="copy.withdrawn" if status == "withdrawn" else "copy.restored",
            entity_type="copy", entity_id=copy.id, before=before, after=copy_snapshot(copy),
        )  # fmt: skip
    db.commit()
    return copy
