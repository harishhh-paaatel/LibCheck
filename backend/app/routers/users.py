from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import AdminUser, Pagination, ReadDb, StaffUser, WriteDb
from app.routers.responses import errors
from app.schemas.common import Page
from app.schemas.user import (
    ActiveUpdateRequest,
    MemberOut,
    Role,
    RoleUpdateRequest,
    UserOut,
    UserUpdateRequest,
)
from app.services import users as user_service

router = APIRouter(tags=["Auth & Users"])


@router.get(
    "/users",
    response_model=Page[UserOut],
    summary="List users (admin)",
    description="Paginated list of all users. Filter by role, active flag, or text in name/email.",
    responses=errors(401, 403, 422),
)
def list_users(
    _admin: AdminUser,
    db: ReadDb,
    paging: Pagination,
    role: Role | None = None,
    is_active: bool | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Text in name or email")] = None,
) -> Page[UserOut]:
    items, total = user_service.list_users(db, paging.page, paging.page_size, role, is_active, q)
    return Page[UserOut](
        items=[UserOut.model_validate(u) for u in items],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get(
    "/users/{user_id}",
    response_model=UserOut,
    summary="Get one user (admin)",
    description="Returns a single user by id.",
    responses=errors(401, 403, 404),
)
def get_user(user_id: int, _admin: AdminUser, db: ReadDb) -> UserOut:
    return UserOut.model_validate(user_service.get_user(db, user_id))


@router.patch(
    "/users/{user_id}",
    response_model=UserOut,
    summary="Edit a user's name or email (admin)",
    description=(
        "Changes the name and/or email. Writes an audit entry with before and after values."
    ),
    responses=errors(401, 403, 404, 409, 422),
)
def update_user(user_id: int, body: UserUpdateRequest, admin: AdminUser, db: WriteDb) -> UserOut:
    user = user_service.update_profile(db, admin, user_id, body.name, body.email)
    return UserOut.model_validate(user)


@router.patch(
    "/users/{user_id}/role",
    response_model=UserOut,
    summary="Change a user's role (admin)",
    description=(
        "Sets the role to member, librarian or admin. The user's existing tokens stop "
        "working immediately. An admin cannot change their own role."
    ),
    responses=errors(401, 403, 404, 409, 422),
)
def change_role(user_id: int, body: RoleUpdateRequest, admin: AdminUser, db: WriteDb) -> UserOut:
    return UserOut.model_validate(user_service.set_role(db, admin, user_id, body.role))


@router.patch(
    "/users/{user_id}/active",
    response_model=UserOut,
    summary="Enable or disable a user (admin)",
    description=(
        "A disabled user cannot log in, and their existing tokens stop working "
        "immediately. An admin cannot disable themselves."
    ),
    responses=errors(401, 403, 404, 409, 422),
)
def change_active(
    user_id: int, body: ActiveUpdateRequest, admin: AdminUser, db: WriteDb
) -> UserOut:
    return UserOut.model_validate(user_service.set_active(db, admin, user_id, body.is_active))


@router.get(
    "/members",
    response_model=Page[MemberOut],
    summary="Find members by name or email (librarian)",
    description=(
        "Desk lookup. Returns only id, name and email of active members. Needs at "
        "least 2 characters to search."
    ),
    responses=errors(401, 403, 422),
)
def find_members(
    _staff: StaffUser,
    db: ReadDb,
    paging: Pagination,
    q: Annotated[str, Query(min_length=2, max_length=100, description="Name or email text")],
) -> Page[MemberOut]:
    items, total = user_service.search_members(db, q.strip(), paging.page, paging.page_size)
    return Page[MemberOut](
        items=[MemberOut.model_validate(u) for u in items],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )
