from pydantic import BaseModel


class Page[T](BaseModel):
    """Every list endpoint returns this."""

    items: list[T]
    total: int
    page: int
    page_size: int
