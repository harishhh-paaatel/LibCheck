from typing import Annotated, Literal

from fastapi import APIRouter, Query, status

from app.deps import AppSettings, CurrentUser, Pagination, ReadDb, StaffUser, WriteDb
from app.models.base import utcnow
from app.routers.responses import errors
from app.schemas.common import Page
from app.schemas.loan import LoanCreate, LoanOut
from app.services import loans as service

router = APIRouter(prefix="/loans", tags=["Circulation"])


@router.post(
    "",
    response_model=LoanOut,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a loan (librarian)",
    description=(
        "Lends the copy with this barcode to a member for 14 days. Fails with 409 if the "
        "copy is already on loan, held, or withdrawn, or if the member has reached the "
        "limit of 5 active loans."
    ),
    responses=errors(401, 403, 404, 409, 422),
)
def issue_loan(body: LoanCreate, staff: StaffUser, db: WriteDb, settings: AppSettings) -> LoanOut:
    loan = service.borrow(db, settings, staff, body.user_id, body.barcode)
    return LoanOut.from_loan(loan, settings, utcnow())


@router.get(
    "",
    response_model=Page[LoanOut],
    summary="List loans",
    description=(
        "A member sees only their own loans. Librarians and admins see all loans and can "
        "filter by `user_id`, `barcode` and `status` (active, returned, overdue)."
    ),
    responses=errors(401, 403, 422),
)
def list_loans(
    user: CurrentUser,
    db: ReadDb,
    paging: Pagination,
    settings: AppSettings,
    user_id: int | None = None,
    barcode: Annotated[str | None, Query(max_length=40)] = None,
    status: Literal["active", "returned", "overdue"] | None = None,
) -> Page[LoanOut]:
    now = utcnow()
    items, total = service.list_loans(
        db, user, paging.page, paging.page_size, user_id, barcode, status, now
    )
    return Page[LoanOut](
        items=[LoanOut.from_loan(loan, settings, now) for loan in items],
        total=total, page=paging.page, page_size=paging.page_size,
    )  # fmt: skip


@router.get(
    "/{loan_id}",
    response_model=LoanOut,
    summary="Get one loan",
    description="A member can only open their own loans (404 for anyone else's).",
    responses=errors(401, 404),
)
def get_loan(loan_id: int, user: CurrentUser, db: ReadDb, settings: AppSettings) -> LoanOut:
    return LoanOut.from_loan(service.get_loan(db, loan_id, user), settings, utcnow())


@router.post(
    "/{loan_id}/return",
    response_model=LoanOut,
    summary="Return a loan (librarian)",
    description=(
        "Closes the loan and frees the copy in one transaction, together with the audit "
        "entry. 409 if it was already returned."
    ),
    responses=errors(401, 403, 404, 409),
)
def return_loan(loan_id: int, staff: StaffUser, db: WriteDb, settings: AppSettings) -> LoanOut:
    loan = service.return_loan(db, settings, staff, loan_id)
    return LoanOut.from_loan(loan, settings, utcnow())


@router.post(
    "/{loan_id}/renew",
    response_model=LoanOut,
    summary="Renew a loan",
    description=(
        "Extends the due date by 14 days. A member can renew only their own loans. "
        "409 if renewed twice already, overdue, or already returned."
    ),
    responses=errors(401, 404, 409),
)
def renew_loan(loan_id: int, user: CurrentUser, db: WriteDb, settings: AppSettings) -> LoanOut:
    loan = service.renew(db, settings, user, loan_id)
    return LoanOut.from_loan(loan, settings, utcnow())
