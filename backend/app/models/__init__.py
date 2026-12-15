"""Import every model here so Base.metadata knows all tables (Alembic needs this)."""

from app.models.base import Base
from app.models.user import User

__all__ = ["Base", "User"]
