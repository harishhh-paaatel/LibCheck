"""Small helpers shared by services."""

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


def paginate(db: Session, query: Select, page: int, page_size: int) -> tuple[list, int]:
    """Return (rows for this page, total rows). The count is done in SQL."""
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = db.scalars(query.limit(page_size).offset((page - 1) * page_size)).all()
    return list(rows), total or 0


def like_pattern(text: str) -> str:
    """Turn user text into a safe LIKE pattern: % and _ typed by the user are literal."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
