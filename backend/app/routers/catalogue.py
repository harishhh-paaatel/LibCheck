"""Authors and categories."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.deps import CurrentUser, Pagination, ReadDb, StaffUser, WriteDb
from app.routers.responses import errors
from app.schemas.catalogue import AuthorCreate, AuthorOut, CategoryCreate, CategoryOut
from app.schemas.common import Page
from app.services import catalogue as service

router = APIRouter(tags=["Catalogue & Inventory"])


@router.get(
    "/authors",
    response_model=Page[AuthorOut],
    summary="List authors",
    description="Paginated, sorted by name. Optional `q` filters by name.",
    responses=errors(401, 422),
)
def list_authors(
    _user: CurrentUser,
    db: ReadDb,
    paging: Pagination,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[AuthorOut]:
    items, total = service.list_authors(db, paging.page, paging.page_size, q)
    return Page[AuthorOut](
        items=[AuthorOut.model_validate(a) for a in items],
        total=total, page=paging.page, page_size=paging.page_size,
    )  # fmt: skip


@router.post(
    "/authors",
    response_model=AuthorOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an author (librarian)",
    description="Adds an author. Names are unique, ignoring upper/lower case.",
    responses=errors(401, 403, 409, 422),
)
def create_author(body: AuthorCreate, staff: StaffUser, db: WriteDb) -> AuthorOut:
    return AuthorOut.model_validate(service.create_author(db, staff, body.name))


@router.get(
    "/categories",
    response_model=list[CategoryOut],
    summary="List categories",
    description="All categories, sorted by name. There are few, so this is not paginated.",
    responses=errors(401),
)
def list_categories(_user: CurrentUser, db: ReadDb) -> list[CategoryOut]:
    return [CategoryOut.model_validate(c) for c in service.list_categories(db)]


@router.post(
    "/categories",
    response_model=CategoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a category (librarian)",
    description="Adds a category. Names are unique, ignoring upper/lower case.",
    responses=errors(401, 403, 409, 422),
)
def create_category(body: CategoryCreate, staff: StaffUser, db: WriteDb) -> CategoryOut:
    return CategoryOut.model_validate(service.create_category(db, staff, body.name))
