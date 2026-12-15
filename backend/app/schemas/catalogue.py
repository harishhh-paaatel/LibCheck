import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import Page

BARCODE_PATTERN = re.compile(r"^[A-Za-z0-9-]{3,40}$")


def clean_isbn(value: str) -> str:
    """Remove hyphens/spaces, upper-case a trailing x. Must end up as ISBN-10 or ISBN-13."""
    isbn = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"\d{13}|\d{9}[\dX]", isbn):
        raise ValueError("isbn must be 10 or 13 digits (a final X is allowed for ISBN-10)")
    return isbn


class AuthorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class AuthorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=150)

    @field_validator("name")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class CategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class BookOut(BaseModel):
    """total_copies and available_copies are calculated from the copies table, not stored."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    isbn: str
    title: str
    description: str | None
    published_year: int | None
    category: CategoryOut
    authors: list[AuthorOut]
    total_copies: int = Field(description="Copies that are not withdrawn")
    available_copies: int = Field(description="Copies that can be borrowed right now")


class BookPage(Page[BookOut]):
    search_mode: Literal["fts", "fuzzy"] | None = Field(
        default=None,
        description="fts = normal ranked search; fuzzy = nothing matched exactly, "
        "so these are similar-looking titles/authors (typo tolerance); null = no search text",
    )


class BookCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    isbn: str
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    published_year: int | None = Field(default=None, ge=1000, le=2100)
    category_id: int
    author_ids: list[int] = Field(min_length=1, max_length=10)

    @field_validator("isbn")
    @classmethod
    def isbn_ok(cls, v: str) -> str:
        return clean_isbn(v)

    @field_validator("title")
    @classmethod
    def title_ok(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("title must not be blank")
        return v


class BookUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    isbn: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    published_year: int | None = Field(default=None, ge=1000, le=2100)
    category_id: int | None = None
    author_ids: list[int] | None = Field(default=None, min_length=1, max_length=10)

    @field_validator("isbn")
    @classmethod
    def isbn_ok(cls, v: str | None) -> str | None:
        return clean_isbn(v) if v is not None else None

    @model_validator(mode="after")
    def at_least_one(self) -> "BookUpdate":
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self


class BookRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    isbn: str


class CopyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    barcode: str
    status: Literal["available", "on_loan", "on_hold", "withdrawn"]
    book: BookRef


class CopyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    barcode: str

    @field_validator("barcode")
    @classmethod
    def barcode_ok(cls, v: str) -> str:
        v = v.strip()
        if not BARCODE_PATTERN.match(v):
            raise ValueError("barcode must be 3-40 letters, digits or hyphens")
        return v


class CopyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Staff can only withdraw a copy or put it back. on_loan / on_hold are set by
    # circulation actions, never by hand.
    status: Literal["available", "withdrawn"]
