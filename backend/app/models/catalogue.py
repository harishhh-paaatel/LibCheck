from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, func, select
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utcnow

COPY_STATUSES = ("available", "on_loan", "on_hold", "withdrawn")


class Author(Base):
    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), unique=True)


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)


class BookAuthor(Base):
    """Link table: a book has many authors, an author has many books."""

    __tablename__ = "book_authors"

    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id"), primary_key=True)
    __table_args__ = (Index("ix_book_authors_author_id", "author_id"),)


class Book(Base):
    """A book is the TITLE. Physical items are `Copy` rows."""

    __tablename__ = "books"
    __table_args__ = (
        CheckConstraint(
            "published_year IS NULL OR published_year BETWEEN 1000 AND 2100",
            name="published_year_range",
        ),
        Index("ix_books_category_id", "category_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    isbn: Mapped[str] = mapped_column(String(13), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, default=None)
    published_year: Mapped[int | None] = mapped_column(default=None)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    category: Mapped[Category] = relationship(lazy="joined")
    authors: Mapped[list[Author]] = relationship(
        secondary="book_authors", order_by="Author.name", lazy="selectin"
    )


class Copy(Base):
    """One physical item with its own barcode and status."""

    __tablename__ = "copies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('available', 'on_loan', 'on_hold', 'withdrawn')", name="status_valid"
        ),
        Index("ix_copies_book_id_status", "book_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    barcode: Mapped[str] = mapped_column(String(40), unique=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"))
    status: Mapped[str] = mapped_column(String(20), default="available", server_default="available")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    book: Mapped[Book] = relationship(lazy="joined")


# Calculated, never stored: how many copies exist / can be borrowed right now.
Book.total_copies = column_property(
    select(func.count(Copy.id))
    .where(Copy.book_id == Book.id, Copy.status != "withdrawn")
    .correlate_except(Copy)
    .scalar_subquery()
)
Book.available_copies = column_property(
    select(func.count(Copy.id))
    .where(Copy.book_id == Book.id, Copy.status == "available")
    .correlate_except(Copy)
    .scalar_subquery()
)
