from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, func, select, text
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utcnow
from app.models.loan import Loan
from app.models.user import User


class Fine(Base):
    """A late fine. One row per loan, created only when a book is returned late.

    Money is integer paise. What is still owed is CALCULATED, never stored:
        owed = amount_paise - waived_paise - (sum of payments)
    """

    __tablename__ = "fines"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint("waived_paise >= 0", name="waived_non_negative"),
        CheckConstraint("waived_paise <= amount_paise", name="waived_within_amount"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loans.id"), unique=True)
    amount_paise: Mapped[int]
    waived_paise: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    waived_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)
    waived_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    loan: Mapped[Loan] = relationship(lazy="joined")
    # Who owes the fine is whoever borrowed: read through the loan, never stored twice (3NF).
    user: Mapped[User] = relationship(
        secondary="loans",
        primaryjoin="Fine.loan_id == Loan.id",
        secondaryjoin="Loan.user_id == User.id",
        viewonly=True,
        lazy="joined",
    )
    payments: Mapped[list["FinePayment"]] = relationship(order_by="FinePayment.id", lazy="selectin")

    @property
    def owed_paise(self) -> int:
        return self.amount_paise - self.waived_paise - self.paid_paise


class FinePayment(Base):
    """One payment (fines can be paid in parts). Rows are never changed or deleted."""

    __tablename__ = "fine_payments"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        Index("ix_fine_payments_fine_id", "fine_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fine_id: Mapped[int] = mapped_column(ForeignKey("fines.id"))
    amount_paise: Mapped[int]
    paid_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    received_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))


Fine.user_id = column_property(
    select(Loan.user_id).where(Loan.id == Fine.loan_id).correlate_except(Loan).scalar_subquery()
)

Fine.paid_paise = column_property(
    select(func.coalesce(func.sum(FinePayment.amount_paise), 0))
    .where(FinePayment.fine_id == Fine.id)
    .correlate_except(FinePayment)
    .scalar_subquery()
)

# Loan -> its fine (if any). Read-only convenience for showing the charged fine.
Loan.fine = relationship(Fine, uselist=False, viewonly=True, lazy="joined")
