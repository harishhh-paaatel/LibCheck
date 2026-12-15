from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.loan import Loan
from app.services.fine_rules import calculate_fine_paise
from app.settings import Settings


class LoanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int
    barcode: str = Field(min_length=3, max_length=40)


class LoanBookRef(BaseModel):
    id: int
    title: str


class LoanUserRef(BaseModel):
    id: int
    name: str
    email: str


class LoanOut(BaseModel):
    id: int
    book: LoanBookRef
    copy_id: int
    barcode: str
    user: LoanUserRef
    borrowed_at: datetime
    due_at: datetime
    returned_at: datetime | None
    renewals_count: int
    is_overdue: bool = Field(description="Active and past the due time")
    fine_paise: int = Field(description="Fine charged when this loan was returned late (or 0)")
    expected_fine_paise: int = Field(
        description="For an overdue active loan: the fine if returned now. Otherwise 0."
    )

    @classmethod
    def from_loan(cls, loan: Loan, settings: Settings, now: datetime) -> "LoanOut":
        overdue = loan.returned_at is None and loan.due_at < now
        expected = (
            calculate_fine_paise(
                loan.due_at, now, settings.fine_per_day_paise, settings.fine_cap_paise
            )
            if overdue
            else 0
        )
        return cls(
            id=loan.id,
            book=LoanBookRef(id=loan.copy.book.id, title=loan.copy.book.title),
            copy_id=loan.copy.id,
            barcode=loan.copy.barcode,
            user=LoanUserRef(id=loan.user.id, name=loan.user.name, email=loan.user.email),
            borrowed_at=loan.borrowed_at,
            due_at=loan.due_at,
            returned_at=loan.returned_at,
            renewals_count=loan.renewals_count,
            is_overdue=overdue,
            fine_paise=loan.fine.amount_paise if loan.fine else 0,
            expected_fine_paise=expected,
        )
