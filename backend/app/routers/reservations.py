from typing import Literal

from fastapi import APIRouter, status

from app.deps import AppSettings, CurrentUser, Pagination, ReadDb, WriteDb
from app.models.base import utcnow
from app.routers.responses import errors
from app.schemas.common import Page
from app.schemas.reservation import ReservationCreate, ReservationOut
from app.services import reservations as service

router = APIRouter(prefix="/reservations", tags=["Circulation"])


@router.post(
    "",
    response_model=ReservationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Reserve a book",
    description=(
        "Reserve a book. If a copy is on the shelf it is held for you straight away (status "
        "`ready`) and must be collected within 24 hours; otherwise you join the queue "
        "(`queued`). One active reservation per member per book, and loans plus reservations "
        "are limited like loans (409 `reservation_limit_reached`)."
    ),
    responses=errors(401, 404, 409, 422),
)
def reserve(body: ReservationCreate, user: CurrentUser, db: WriteDb, settings: AppSettings):
    reservation = service.reserve(db, settings, user, body.book_id)
    return ReservationOut.from_reservation(reservation, utcnow())


@router.get(
    "",
    response_model=Page[ReservationOut],
    summary="List reservations",
    description=(
        "A member sees only their own. Librarians and admins see all and can filter by "
        "`user_id`, `book_id` and `status` (active, queued, ready, fulfilled, cancelled, expired)."
    ),
    responses=errors(401, 403, 422),
)
def list_reservations(
    user: CurrentUser,
    db: ReadDb,
    paging: Pagination,
    user_id: int | None = None,
    book_id: int | None = None,
    status: Literal["active", "queued", "ready", "fulfilled", "cancelled", "expired"] | None = None,
) -> Page[ReservationOut]:
    now = utcnow()
    items, total = service.list_reservations(
        db, user, paging.page, paging.page_size, user_id, book_id, status
    )
    return Page[ReservationOut](
        items=[ReservationOut.from_reservation(r, now) for r in items],
        total=total, page=paging.page, page_size=paging.page_size,
    )  # fmt: skip


@router.delete(
    "/{reservation_id}",
    response_model=ReservationOut,
    summary="Cancel a reservation",
    description=(
        "Cancels a queued or ready reservation. A member can cancel only their own (404 "
        "otherwise). If it was holding a copy, the copy passes to the next person in line."
    ),
    responses=errors(401, 404, 409),
)
def cancel_reservation(reservation_id: int, user: CurrentUser, db: WriteDb, settings: AppSettings):
    reservation = service.cancel(db, settings, user, reservation_id)
    return ReservationOut.from_reservation(reservation, utcnow())
