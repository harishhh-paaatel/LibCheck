"""FastAPI dependencies shared by routers."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.errors import Forbidden, Unauthorized, Unprocessable
from app.models.user import User
from app.security import decode_access_token
from app.settings import Settings


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


AppSettings = Annotated[Settings, Depends(get_settings_dep)]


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


# ---- who is calling? -------------------------------------------------------

# auto_error=False so a missing header gives OUR error format, not FastAPI's default.
bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token from POST /auth/login")


def get_current_user(
    request: Request,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:
    """Check the token AND the database, on every request.

    The token alone is not enough. The user must still exist, still be active, and the
    token_version inside the token must still match. That is how a disabled user or a
    changed role loses access immediately instead of when the token expires.
    The role used for permission checks comes from the database, not from the token.
    """
    if credentials is None:
        raise Unauthorized("You are not logged in.", "not_authenticated")
    user_id, token_version = decode_access_token(credentials.credentials, settings)
    with request.app.state.db.read_session() as db:
        user = db.get(User, user_id)
        if user is None or not user.is_active or user.token_version != token_version:
            raise Unauthorized(
                "Your session is no longer valid. Please log in again.", "session_revoked"
            )
        db.expunge(user)  # detach: keep the loaded values, release the session
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*allowed: str) -> Callable[[User], User]:
    def checker(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise Forbidden("You do not have permission to do this.", "forbidden")
        return user

    return checker


# Roles are checked on the server for every request, not only by hiding buttons.
StaffUser = Annotated[User, Depends(require_roles("librarian", "admin"))]
AdminUser = Annotated[User, Depends(require_roles("admin"))]


# ---- pagination ------------------------------------------------------------


@dataclass
class PageParams:
    page: int
    page_size: int


def get_page_params(
    settings: AppSettings,
    page: Annotated[int, Query(ge=1, description="Page number, starting at 1")] = 1,
    page_size: Annotated[int | None, Query(ge=1, description="Items per page")] = None,
) -> PageParams:
    size = page_size or settings.default_page_size
    if size > settings.max_page_size:
        raise Unprocessable(
            f"page_size cannot be more than {settings.max_page_size}.", "page_size_too_large"
        )
    return PageParams(page=page, page_size=size)


Pagination = Annotated[PageParams, Depends(get_page_params)]
