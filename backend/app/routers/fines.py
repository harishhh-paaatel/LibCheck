from typing import Annotated, Literal

from fastapi import APIRouter, Query, status

from app.deps import AdminUser, CurrentUser, Pagination, ReadDb, StaffUser, WriteDb
from app.routers.responses import errors
from app.schemas.common import Page
from app.schemas.fine import FineOut, PaymentCreate
from app.services import fines as service

router = APIRouter(prefix="/fines", tags=["Circulation"])


@router.get(
    "",
    response_model=Page[FineOut],
    summary="List fines",
    description=(
        "A member sees only their own fines. Librarians and admins see all and can filter by "
        "`user_id` and `status` (open = still owed, settled). Amounts are integer paise."
    ),
    responses=errors(401, 403, 422),
)
def list_fines(
    user: CurrentUser,
    db: ReadDb,
    paging: Pagination,
    user_id: Annotated[int | None, Query()] = None,
    status: Literal["open", "settled"] | None = None,
) -> Page[FineOut]:
    items, total = service.list_fines(db, user, paging.page, paging.page_size, user_id, status)
    return Page[FineOut](
        items=[FineOut.model_validate(f) for f in items],
        total=total, page=paging.page, page_size=paging.page_size,
    )  # fmt: skip


@router.get(
    "/{fine_id}",
    response_model=FineOut,
    summary="Get one fine",
    description="Includes its payments. A member can only open their own fines (404 otherwise).",
    responses=errors(401, 404),
)
def get_fine(fine_id: int, user: CurrentUser, db: ReadDb) -> FineOut:
    return FineOut.model_validate(service.get_fine(db, fine_id, user))


@router.post(
    "/{fine_id}/payments",
    response_model=FineOut,
    status_code=status.HTTP_201_CREATED,
    summary="Record a fine payment (librarian)",
    description=(
        "Records a cash payment in paise. Part payments are allowed. A payment larger than "
        "the amount still owed is rejected with 409 `overpayment`."
    ),
    responses=errors(401, 403, 404, 409, 422),
)
def pay_fine(fine_id: int, body: PaymentCreate, staff: StaffUser, db: WriteDb) -> FineOut:
    return FineOut.model_validate(service.record_payment(db, staff, fine_id, body.amount_paise))


@router.post(
    "/{fine_id}/waive",
    response_model=FineOut,
    summary="Waive the remaining balance of a fine (admin)",
    description=(
        "Waives everything still owed on the fine (no partial waiving). 409 if nothing is owed."
    ),
    responses=errors(401, 403, 404, 409),
)
def waive_fine(fine_id: int, admin: AdminUser, db: WriteDb) -> FineOut:
    return FineOut.model_validate(service.waive(db, admin, fine_id))
