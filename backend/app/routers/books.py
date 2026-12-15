from fastapi import APIRouter, Response, status

from app.deps import CurrentUser, Pagination, ReadDb, StaffUser, WriteDb
from app.routers.responses import errors
from app.schemas.catalogue import BookCreate, BookOut, BookUpdate
from app.schemas.common import Page
from app.services import catalogue as service

router = APIRouter(prefix="/books", tags=["Catalogue & Inventory"])


@router.get(
    "",
    response_model=Page[BookOut],
    summary="List books",
    description=(
        "Paginated catalogue sorted by title. Filter by `category_id`, `author_id` and "
        "`available` (true = at least one copy can be borrowed now). Availability is "
        "calculated from the copies table."
    ),
    responses=errors(401, 422),
)
def list_books(
    _user: CurrentUser,
    db: ReadDb,
    paging: Pagination,
    category_id: int | None = None,
    author_id: int | None = None,
    available: bool | None = None,
) -> Page[BookOut]:
    items, total = service.list_books(
        db, paging.page, paging.page_size, category_id, author_id, available
    )
    return Page[BookOut](
        items=[BookOut.model_validate(b) for b in items],
        total=total, page=paging.page, page_size=paging.page_size,
    )  # fmt: skip


@router.get(
    "/{book_id}",
    response_model=BookOut,
    summary="Get one book",
    description="Book details with authors, category and copy counts.",
    responses=errors(401, 404),
)
def get_book(book_id: int, _user: CurrentUser, db: ReadDb) -> BookOut:
    return BookOut.model_validate(service.get_book(db, book_id))


@router.post(
    "",
    response_model=BookOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a book (librarian)",
    description="Adds a title to the catalogue. Add physical copies separately.",
    responses=errors(401, 403, 404, 409, 422),
)
def create_book(body: BookCreate, staff: StaffUser, db: WriteDb) -> BookOut:
    return BookOut.model_validate(service.create_book(db, staff, body))


@router.patch(
    "/{book_id}",
    response_model=BookOut,
    summary="Edit a book (librarian)",
    description="Changes any of the book's fields. Writes an audit entry with before/after.",
    responses=errors(401, 403, 404, 409, 422),
)
def update_book(book_id: int, body: BookUpdate, staff: StaffUser, db: WriteDb) -> BookOut:
    return BookOut.model_validate(service.update_book(db, staff, book_id, body))


@router.delete(
    "/{book_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a book (librarian)",
    description=(
        "Only possible for a book with no copies, loans or reservations. Otherwise 409: "
        "withdraw the copies instead, so history is never lost."
    ),
    responses=errors(401, 403, 404, 409),
)
def delete_book(book_id: int, staff: StaffUser, db: WriteDb) -> Response:
    service.delete_book(db, staff, book_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
