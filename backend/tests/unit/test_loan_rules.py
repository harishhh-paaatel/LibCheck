"""Business rules from app/services/loans.py, called directly with an explicit clock."""

from datetime import timedelta

import pytest

from app.errors import Conflict
from app.models.base import utcnow
from app.services import catalogue, loans
from tests.factories import seed_catalogue


@pytest.fixture
def stock(app, admin, db):
    """Six copies of one book."""
    seeded = seed_catalogue(app, admin)
    codes = [seeded.barcode] + [
        catalogue.add_copy(db, app.state.settings, admin, seeded.book_id, f"U-{i}").barcode
        for i in range(5)
    ]
    return codes


def test_limit_is_exactly_five_active_loans(app, db, admin, member, stock):
    settings = app.state.settings
    for code in stock[:5]:
        loans.borrow(db, settings, admin, member.id, code)
    with pytest.raises(Conflict) as error:
        loans.borrow(db, settings, admin, member.id, stock[5])
    assert error.value.code == "loan_limit_reached"
    assert loans.active_loan_count(db, member.id) == 5


def test_limit_comes_from_settings(app, db, admin, member, stock):
    tight = app.state.settings.model_copy(update={"max_active_loans": 1})
    loans.borrow(db, tight, admin, member.id, stock[0])
    with pytest.raises(Conflict):
        loans.borrow(db, tight, admin, member.id, stock[1])


def test_returned_loans_do_not_count(app, db, admin, member, stock):
    settings = app.state.settings
    first = loans.borrow(db, settings, admin, member.id, stock[0])
    loans.return_loan(db, settings, admin, first.id)
    assert loans.active_loan_count(db, member.id) == 0


def test_renewal_rules(app, db, admin, member, stock):
    settings = app.state.settings
    now = utcnow()
    loan = loans.borrow(db, settings, admin, member.id, stock[0], now=now)
    original_due = loan.due_at
    loans.renew(db, settings, member, loan.id, now=now)
    loans.renew(db, settings, member, loan.id, now=now)
    assert loan.due_at == original_due + timedelta(days=28)
    with pytest.raises(Conflict) as error:
        loans.renew(db, settings, member, loan.id, now=now)
    assert error.value.code == "renewal_limit_reached"


def test_cannot_renew_when_overdue_even_by_one_second(app, db, admin, member, stock):
    settings = app.state.settings
    now = utcnow()
    loan = loans.borrow(db, settings, admin, member.id, stock[0], now=now)
    just_late = loan.due_at + timedelta(seconds=1)
    with pytest.raises(Conflict) as error:
        loans.renew(db, settings, member, loan.id, now=just_late)
    assert error.value.code == "loan_overdue"


def test_can_renew_right_up_to_the_due_time(app, db, admin, member, stock):
    settings = app.state.settings
    now = utcnow()
    loan = loans.borrow(db, settings, admin, member.id, stock[0], now=now)
    loans.renew(db, settings, member, loan.id, now=loan.due_at)  # exactly due: not yet overdue
    assert loan.renewals_count == 1
