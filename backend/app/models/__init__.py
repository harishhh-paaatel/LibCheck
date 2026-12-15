"""Import every model here so Base.metadata knows all tables (Alembic needs this)."""

from app.models.audit import AuditLog
from app.models.base import Base
from app.models.catalogue import Author, Book, BookAuthor, Category, Copy
from app.models.loan import Loan
from app.models.user import User

__all__ = ["Author", "AuditLog", "Base", "Book", "BookAuthor", "Category", "Copy", "Loan", "User"]
