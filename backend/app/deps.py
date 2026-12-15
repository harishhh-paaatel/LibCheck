"""FastAPI dependencies shared by routers."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.settings import Settings


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_read_db(request: Request) -> Iterator[Session]:
    """Session for GET-style requests: plain BEGIN, never takes the write lock."""
    db = request.app.state.db.read_session()
    try:
        yield db
    finally:
        db.rollback()  # nothing to save; just end the read transaction
        db.close()


def get_write_db(request: Request) -> Iterator[Session]:
    """Session for requests that change data: BEGIN IMMEDIATE.

    Services call db.commit() themselves when the whole action succeeded. If anything
    raises before that, this `finally` rolls everything back.
    """
    db = request.app.state.db.write_session()
    try:
        yield db
    finally:
        db.rollback()  # no-op after a commit; undoes everything otherwise
        db.close()


ReadDb = Annotated[Session, Depends(get_read_db)]
WriteDb = Annotated[Session, Depends(get_write_db)]
AppSettings = Annotated[Settings, Depends(get_settings_dep)]
