from typing import Annotated

from fastapi import APIRouter, Path, status

from app.deps import AppSettings, ReadDb, StaffUser, WriteDb
from app.routers.responses import errors
from app.schemas.catalogue import CopyCreate, CopyOut, CopyUpdate
from app.services import catalogue as service

router = APIRouter(tags=["Catalogue & Inventory"])


@router.get(
    "/books/{book_id}/copies",
    response_model=list[CopyOut],
    summary="List the copies of a book (librarian)",
    description="Every physical copy of the book, including withdrawn ones.",
    responses=errors(401, 403, 404),
)
def list_copies(book_id: int, _staff: StaffUser, db: ReadDb) -> list[CopyOut]:
    return [CopyOut.model_validate(c) for c in service.list_copies(db, book_id)]


@router.post(
    "/books/{book_id}/copies",
    response_model=CopyOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a physical copy (librarian)",
    description="Registers a copy with a unique barcode. It starts as available.",
    responses=errors(401, 403, 404, 409, 422),
)
def add_copy(
    book_id: int, body: CopyCreate, staff: StaffUser, db: WriteDb, settings: AppSettings
) -> CopyOut:
    return CopyOut.model_validate(service.add_copy(db, settings, staff, book_id, body.barcode))


@router.get(
    "/copies/by-barcode/{barcode}",
    response_model=CopyOut,
    summary="Find a copy by barcode (librarian)",
    description="Desk lookup by the barcode printed on the item.",
    responses=errors(401, 403, 404),
)
def copy_by_barcode(
    barcode: Annotated[str, Path(min_length=3, max_length=40)], _staff: StaffUser, db: ReadDb
) -> CopyOut:
    return CopyOut.model_validate(service.get_copy_by_barcode(db, barcode))


@router.patch(
    "/copies/{copy_id}",
    response_model=CopyOut,
    summary="Withdraw or restore a copy (librarian)",
    description=(
        "Sets the status to `withdrawn` (lost, damaged, retired) or back to `available`. "
        "A copy that is on loan or on hold cannot be changed (409). Copies are never deleted."
    ),
    responses=errors(401, 403, 404, 409, 422),
)
def update_copy(
    copy_id: int, body: CopyUpdate, staff: StaffUser, db: WriteDb, settings: AppSettings
) -> CopyOut:
    return CopyOut.model_validate(
        service.set_copy_status(db, settings, staff, copy_id, body.status)
    )
