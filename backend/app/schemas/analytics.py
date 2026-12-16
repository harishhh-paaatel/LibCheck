from datetime import date

from pydantic import BaseModel, Field


class TopBook(BaseModel):
    book_id: int
    title: str
    loan_count: int


class WeekCount(BaseModel):
    week_start: date = Field(description="Monday of the week (UTC)")
    loan_count: int


class LoanStatus(BaseModel):
    current: int = Field(description="Loans not yet returned")
    overdue: int = Field(description="Not returned and past the due time")
    returned: int


class FinesSummary(BaseModel):
    charged_paise: int
    paid_paise: int
    waived_paise: int
    owed_paise: int


class CategoryUsage(BaseModel):
    category_id: int
    name: str
    book_count: int
    loan_count: int
