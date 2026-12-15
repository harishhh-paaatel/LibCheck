from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.base import utcnow
from app.models.catalogue import Copy
from app.models.loan import Loan
from app.services import catalogue
from tests.factories import seed_catalogue
from tests.helpers import set_loan_times

API = "/api/v1"


@pytest.fixture
def seeded(app, admin):
    return seed_catalogue(app, admin)


@pytest.fixture
def desk(client, librarian, headers_for):
    """Librarian's helper functions for the loan desk."""
    headers = headers_for(librarian)

    class Desk:
        h = headers

        def issue(self, user, barcode):
            return client.post(
                f"{API}/loans", json={"user_id": user.id, "barcode": barcode}, headers=headers
            )

        def give(self, user, barcode):
            response = self.issue(user, barcode)
            assert response.status_code == 201, response.text
            return response.json()

        def back(self, loan_id):
            return client.post(f"{API}/loans/{loan_id}/return", headers=headers)

    return Desk()


def add_copies(app, admin, book_id, count, prefix="X"):
    with app.state.db.write_session() as db:
        return [
            catalogue.add_copy(db, admin, book_id, f"{prefix}-{i:04d}").barcode
            for i in range(count)
        ]


def copy_status(db_rows, barcode):
    return next(c.status for c in db_rows(Copy) if c.barcode == barcode)


# -------------------------------------------------------------------- borrow


def test_borrow_creates_a_14_day_loan_and_marks_copy_on_loan(
    desk, member, seeded, db_rows, audit_rows
):
    loan = desk.give(member, seeded.barcode)
    assert loan["book"]["title"] == "Seed Book" and loan["user"]["id"] == member.id
    assert loan["renewals_count"] == 0 and loan["returned_at"] is None and not loan["is_overdue"]
    from datetime import datetime

    gap = datetime.fromisoformat(loan["due_at"]) - datetime.fromisoformat(loan["borrowed_at"])
    assert gap == timedelta(days=14)
    assert copy_status(db_rows, seeded.barcode) == "on_loan"
    [row] = audit_rows("loan.issued")
    assert row.after["copy_id"] == seeded.copy_id and row.actor_id != member.id


def test_member_cannot_issue_loans(client, member, seeded, headers_for):
    response = client.post(
        f"{API}/loans",
        json={"user_id": member.id, "barcode": seeded.barcode},
        headers=headers_for(member),
    )
    assert response.status_code == 403


def test_second_borrow_of_same_copy_is_409(desk, create_user, member, seeded):
    desk.give(member, seeded.barcode)
    other = create_user("member")
    response = desk.issue(other, seeded.barcode)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "copy_not_available"


@pytest.mark.parametrize(
    ("status", "code"), [("withdrawn", "copy_withdrawn"), ("on_hold", "copy_on_hold")]
)
def test_withdrawn_or_held_copy_cannot_be_borrowed(desk, member, seeded, app, status, code):
    with app.state.db.write_session() as db:
        db.query(Copy).update({"status": status})
        db.commit()
    response = desk.issue(member, seeded.barcode)
    assert response.status_code == 409 and response.json()["error"]["code"] == code


def test_unknown_barcode_user_and_disabled_user(desk, member, seeded, create_user):
    assert desk.issue(member, "NOPE-1").status_code == 404
    ghost = type("U", (), {"id": 9999})()
    assert desk.issue(ghost, seeded.barcode).status_code == 404
    off = create_user("member", is_active=False)
    response = desk.issue(off, seeded.barcode)
    assert response.status_code == 409 and response.json()["error"]["code"] == "user_disabled"


def test_a_member_can_have_at_most_5_active_loans(desk, member, seeded, app, admin):
    barcodes = add_copies(app, admin, seeded.book_id, 5)
    for code in barcodes:
        desk.give(member, code)
    sixth = desk.issue(member, seeded.barcode)
    assert sixth.status_code == 409 and sixth.json()["error"]["code"] == "loan_limit_reached"


def test_returning_a_book_frees_a_slot_under_the_limit(desk, member, seeded, app, admin):
    barcodes = add_copies(app, admin, seeded.book_id, 5)
    loans = [desk.give(member, code) for code in barcodes]
    assert desk.back(loans[0]["id"]).status_code == 200
    assert desk.issue(member, seeded.barcode).status_code == 201


# -------------------------------------------------------------------- return


def test_return_closes_loan_frees_copy_and_audits(desk, member, seeded, db_rows, audit_rows):
    loan = desk.give(member, seeded.barcode)
    response = desk.back(loan["id"])
    assert response.status_code == 200 and response.json()["returned_at"] is not None
    assert copy_status(db_rows, seeded.barcode) == "available"
    [row] = audit_rows("loan.returned")
    assert row.before["returned_at"] is None and row.after["returned_at"] is not None


def test_double_return_is_409(desk, member, seeded):
    loan = desk.give(member, seeded.barcode)
    desk.back(loan["id"])
    again = desk.back(loan["id"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "loan_already_returned"
    assert desk.back(9999).status_code == 404


def test_member_cannot_return_loans(client, desk, member, seeded, headers_for):
    loan = desk.give(member, seeded.barcode)
    response = client.post(f"{API}/loans/{loan['id']}/return", headers=headers_for(member))
    assert response.status_code == 403


def test_copy_can_be_borrowed_again_after_return(desk, member, create_user, seeded):
    loan = desk.give(member, seeded.barcode)
    desk.back(loan["id"])
    assert desk.issue(create_user("member"), seeded.barcode).status_code == 201


# --------------------------------------------------------------------- renew


def renew(client, loan_id, headers):
    return client.post(f"{API}/loans/{loan_id}/renew", headers=headers)


def test_member_renews_own_loan_up_to_twice(client, desk, member, seeded, headers_for, audit_rows):
    loan = desk.give(member, seeded.barcode)
    h = headers_for(member)
    first = renew(client, loan["id"], h)
    assert first.status_code == 200 and first.json()["renewals_count"] == 1
    from datetime import datetime

    gained = datetime.fromisoformat(first.json()["due_at"]) - datetime.fromisoformat(loan["due_at"])
    assert gained == timedelta(days=14)
    assert renew(client, loan["id"], h).json()["renewals_count"] == 2
    third = renew(client, loan["id"], h)
    assert third.status_code == 409 and third.json()["error"]["code"] == "renewal_limit_reached"
    assert len(audit_rows("loan.renewed")) == 2


def test_overdue_loan_cannot_be_renewed(client, app, desk, member, seeded, headers_for):
    loan = desk.give(member, seeded.barcode)
    set_loan_times(app, loan["id"], due_in_days=-1, borrowed_days_ago=15)
    response = renew(client, loan["id"], headers_for(member))
    assert response.status_code == 409 and response.json()["error"]["code"] == "loan_overdue"


def test_returned_loan_cannot_be_renewed(client, desk, member, seeded, headers_for):
    loan = desk.give(member, seeded.barcode)
    desk.back(loan["id"])
    assert renew(client, loan["id"], headers_for(member)).status_code == 409


def test_member_cannot_renew_someone_elses_loan(
    client, desk, member, create_user, seeded, headers_for
):
    loan = desk.give(member, seeded.barcode)
    stranger = create_user("member")
    response = renew(client, loan["id"], headers_for(stranger))
    assert response.status_code == 404  # we do not even confirm it exists
    assert renew(client, loan["id"], desk.h).status_code == 200  # but staff may


# ------------------------------------------------- privacy: own data only


def test_member_sees_only_own_loans(
    client, desk, member, create_user, app, admin, seeded, headers_for
):
    other = create_user("member")
    other_barcode = add_copies(app, admin, seeded.book_id, 1)[0]
    mine = desk.give(member, seeded.barcode)
    theirs = desk.give(other, other_barcode)
    h = headers_for(member)
    listed = client.get(f"{API}/loans", headers=h).json()
    assert [loan["id"] for loan in listed["items"]] == [mine["id"]]
    assert client.get(f"{API}/loans/{theirs['id']}", headers=h).status_code == 404
    assert client.get(f"{API}/loans/{mine['id']}", headers=h).status_code == 200
    asked = client.get(f"{API}/loans?user_id={other.id}", headers=h)
    assert asked.status_code == 403
    assert client.get(f"{API}/loans?user_id={member.id}", headers=h).json()["total"] == 1


def test_staff_can_filter_loans(client, desk, member, create_user, app, admin, seeded):
    other = create_user("member")
    code2 = add_copies(app, admin, seeded.book_id, 1)[0]
    a = desk.give(member, seeded.barcode)
    desk.give(other, code2)
    desk.back(a["id"])
    h = desk.h
    assert client.get(f"{API}/loans?user_id={member.id}", headers=h).json()["total"] == 1
    assert client.get(f"{API}/loans?barcode={code2}", headers=h).json()["total"] == 1
    assert client.get(f"{API}/loans?status=active", headers=h).json()["total"] == 1
    assert client.get(f"{API}/loans?status=returned", headers=h).json()["total"] == 1
    assert client.get(f"{API}/loans?status=bogus", headers=h).status_code == 422


def test_overdue_loan_shows_the_expected_fine(client, app, desk, member, seeded, headers_for):
    loan = desk.give(member, seeded.barcode)
    set_loan_times(app, loan["id"], due_in_days=-3, borrowed_days_ago=17)
    shown = client.get(f"{API}/loans/{loan['id']}", headers=headers_for(member)).json()
    assert shown["is_overdue"] is True and shown["expected_fine_paise"] == 1500
    overdue = client.get(f"{API}/loans?status=overdue", headers=desk.h).json()
    assert overdue["total"] == 1


# ------------------------------------------------------ simultaneous requests


def test_two_simultaneous_requests_for_the_last_copy_exactly_one_succeeds(
    app, librarian, member, create_user, seeded, headers_for
):
    second_member = create_user("member")
    headers = headers_for(librarian)
    barrier = Barrier(2)

    def attempt(user):
        with TestClient(app) as own_client:
            barrier.wait()  # both threads fire at the same moment
            return own_client.post(
                f"{API}/loans",
                json={"user_id": user.id, "barcode": seeded.barcode},
                headers=headers,
            ).status_code

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(attempt, [member, second_member]))
    assert results == [201, 409]


def test_ten_simultaneous_requests_for_one_copy_exactly_one_succeeds(
    app, librarian, create_user, seeded, headers_for, db_rows
):
    users = [create_user("member") for _ in range(10)]
    headers = headers_for(librarian)
    barrier = Barrier(10)

    def attempt(user):
        with TestClient(app) as own_client:
            barrier.wait()
            return own_client.post(
                f"{API}/loans",
                json={"user_id": user.id, "barcode": seeded.barcode},
                headers=headers,
            ).status_code

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(attempt, users))
    assert results.count(201) == 1 and results.count(409) == 9
    assert len(db_rows(Loan)) == 1


def test_simultaneous_borrows_cannot_push_a_member_over_the_limit(
    app, admin, librarian, member, seeded, headers_for, db_rows
):
    barcodes = add_copies(app, admin, seeded.book_id, 6)  # member already holds 4 below
    headers = headers_for(librarian)
    with TestClient(app) as c:
        for code in barcodes[:4]:
            assert (
                c.post(
                    f"{API}/loans", json={"user_id": member.id, "barcode": code}, headers=headers
                ).status_code
                == 201
            )
    barrier = Barrier(2)

    def attempt(code):
        with TestClient(app) as own_client:
            barrier.wait()
            return own_client.post(
                f"{API}/loans", json={"user_id": member.id, "barcode": code}, headers=headers
            ).status_code

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(attempt, barcodes[4:6]))
    assert results == [201, 409]
    assert len([loan for loan in db_rows(Loan) if loan.returned_at is None]) == 5


# ------------------------------------------------- database-level backstops


def _insert_loan(db, copy_id, user_id, returned=False, due="2026-02-01", borrowed="2026-01-01"):
    returned_sql = "'2026-01-05'" if returned else "NULL"
    db.execute(
        text(
            "INSERT INTO loans "
            "(copy_id, user_id, borrowed_at, due_at, returned_at, renewals_count) "
            f"VALUES ({copy_id}, {user_id}, '{borrowed}', '{due}', {returned_sql}, 0)"
        )
    )


def test_partial_unique_index_allows_one_active_loan_per_copy(app, member, seeded):
    with app.state.db.write_session() as db:
        _insert_loan(db, seeded.copy_id, member.id, returned=True)  # history is fine
        _insert_loan(db, seeded.copy_id, member.id, returned=True)
        _insert_loan(db, seeded.copy_id, member.id)  # first active loan is fine
        with pytest.raises(IntegrityError, match="UNIQUE"):
            _insert_loan(db, seeded.copy_id, member.id)  # second active loan is refused
        db.rollback()


def test_database_checks_on_loans(app, member, seeded):
    with app.state.db.write_session() as db:
        with pytest.raises(IntegrityError, match="due_after_borrowed"):
            _insert_loan(db, seeded.copy_id, member.id, due="2025-01-01")
        db.rollback()
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            _insert_loan(db, 4040, member.id)
        db.rollback()
        _insert_loan(db, seeded.copy_id, member.id)
        with pytest.raises(IntegrityError, match="renewals_range"):
            db.execute(text("UPDATE loans SET renewals_count = 3"))
        db.rollback()


def test_borrowed_times_are_stored_in_utc(desk, member, seeded):
    loan = desk.give(member, seeded.barcode)
    assert loan["borrowed_at"].endswith("Z") or "+00:00" in loan["borrowed_at"]
    assert abs(
        utcnow() - __import__("datetime").datetime.fromisoformat(loan["borrowed_at"])
    ) < timedelta(minutes=1)
