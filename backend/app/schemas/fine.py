from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount_paise: int
    paid_at: datetime


class FineUserRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


class FineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    loan_id: int
    user: FineUserRef
    amount_paise: int = Field(description="Fine charged when the book was returned late")
    waived_paise: int
    paid_paise: int
    created_at: datetime
    payments: list[PaymentOut]

    @computed_field(description="amount - waived - paid (calculated, never stored)")
    @property
    def owed_paise(self) -> int:
        return self.amount_paise - self.waived_paise - self.paid_paise


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_paise: int = Field(
        strict=True, gt=0, le=10_000_000, description="Integer paise (100 = Rs 1)"
    )
