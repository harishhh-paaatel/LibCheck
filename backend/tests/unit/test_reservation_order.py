"""Reservation order (first come, first served), exercised straight on the service."""

from datetime import timedelta

import pytest

from app.errors import Conflict
from app.models.base import utcnow
from app.services import loans, reservations
from tests.factories import seed_catalogue


@pytest.fixture
def setup(app, admin, db, create_user):
    seeded = seed_catalogue(app, admin)
    holder = create_user("member")
    waiting = [create_user("member") for _ in range(3)]
    loan = loans.borrow(db, app.state.settings, admin, holder.id, seeded.barcode)
    return seeded, loan, waiting


def test_queue_positions_follow_the_order_of_reserving(app, db, setup):
    _, _, waiting = setup
    made = [reservations.reserve(db, app.state.settings, u, setup[0].book_id) for u in waiting]
    assert [r.queue_position for r in made] == [1, 2, 3]


def test_copy_goes_to_the_earliest_reservation_not_the_latest(app, db, admin, setup):
    seeded, loan, waiting = setup
    settings = app.state.settings
    made = [reservations.reserve(db, settings, u, seeded.book_id) for u in waiting]
    loans.return_loan(db, settings, admin, loan.id)
    assert [r.status for r in made] == ["ready", "queued", "queued"]


def test_hold_lasts_exactly_the_configured_hours(app, db, admin, setup):
    seeded, loan, waiting = setup
    settings = app.state.settings
    now = utcnow()
    first = reservations.reserve(db, settings, waiting[0], seeded.book_id, now=now)
    loans.return_loan(db, settings, admin, loan.id, now=now)
    assert first.hold_expires_at == now + timedelta(hours=settings.hold_hours)


def test_cancelled_reservation_is_skipped(app, db, admin, setup):
    seeded, loan, waiting = setup
    settings = app.state.settings
    a = reservations.reserve(db, settings, waiting[0], seeded.book_id)
    b = reservations.reserve(db, settings, waiting[1], seeded.book_id)
    reservations.cancel(db, settings, waiting[0], a.id)
    loans.return_loan(db, settings, admin, loan.id)
    assert (a.status, b.status) == ("cancelled", "ready")


def test_expiry_passes_the_copy_down_the_line_in_order(app, db, admin, setup):
    seeded, loan, waiting = setup
    settings = app.state.settings
    now = utcnow()
    made = [reservations.reserve(db, settings, u, seeded.book_id, now=now) for u in waiting]
    loans.return_loan(db, settings, admin, loan.id, now=now)
    later = now + timedelta(hours=settings.hold_hours, minutes=1)
    reservations.expire_holds(db, settings, later)
    assert [r.status for r in made] == ["expired", "ready", "queued"]
    even_later = later + timedelta(hours=settings.hold_hours, minutes=1)
    reservations.expire_holds(db, settings, even_later)
    assert [r.status for r in made] == ["expired", "expired", "ready"]


def test_same_member_cannot_queue_twice(app, db, setup):
    seeded, _, waiting = setup
    reservations.reserve(db, app.state.settings, waiting[0], seeded.book_id)
    with pytest.raises(Conflict) as error:
        reservations.reserve(db, app.state.settings, waiting[0], seeded.book_id)
    assert error.value.code == "already_reserved"
