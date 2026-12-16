from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import ReadDb, StaffUser
from app.routers.responses import errors
from app.schemas.analytics import CategoryUsage, FinesSummary, LoanStatus, TopBook, WeekCount
from app.services import analytics as service

router = APIRouter(prefix="/analytics", tags=["Insights & Notifications"])


@router.get(
    "/top-books",
    response_model=list[TopBook],
    summary="Most borrowed books (librarian)",
    description="Titles with the most loans, all time. `limit` is at most 100.",
    responses=errors(401, 403, 422),
)
def top_books(
    _staff: StaffUser, db: ReadDb, limit: Annotated[int, Query(ge=1, le=100)] = 10
) -> list[TopBook]:
    return [TopBook(**row) for row in service.top_books(db, limit)]


@router.get(
    "/loans-per-week",
    response_model=list[WeekCount],
    summary="Loans per week (librarian)",
    description="Loans issued in each of the last `weeks` weeks (Monday start, UTC).",
    responses=errors(401, 403, 422),
)
def loans_per_week(
    _staff: StaffUser, db: ReadDb, weeks: Annotated[int, Query(ge=1, le=52)] = 12
) -> list[WeekCount]:
    return [WeekCount(**row) for row in service.loans_per_week(db, weeks)]


@router.get(
    "/loan-status",
    response_model=LoanStatus,
    summary="Current and overdue loans (librarian)",
    description="How many loans are open, overdue and returned.",
    responses=errors(401, 403),
)
def loan_status(_staff: StaffUser, db: ReadDb) -> LoanStatus:
    return LoanStatus(**service.loan_status(db))


@router.get(
    "/fines",
    response_model=FinesSummary,
    summary="Fine totals (librarian)",
    description="Fines charged, paid, waived and still owed, in integer paise.",
    responses=errors(401, 403),
)
def fines_summary(_staff: StaffUser, db: ReadDb) -> FinesSummary:
    return FinesSummary(**service.fines_summary(db))


@router.get(
    "/category-usage",
    response_model=list[CategoryUsage],
    summary="Use by category (librarian)",
    description="Number of titles and loans for every category.",
    responses=errors(401, 403),
)
def category_usage(_staff: StaffUser, db: ReadDb) -> list[CategoryUsage]:
    return [CategoryUsage(**row) for row in service.category_usage(db)]
