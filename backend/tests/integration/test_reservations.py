from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.testclient import TestClient

from app.models.audit import AuditLog
from app.models.base import utcnow
from app.models.catalogue import Book, Copy
from app.models.loan import Loan
from app.models.reservation import Reservation
from app.schemas.catalogue import BookCreate
from app.services import catalogue, reservations
from tests.factories import expire_hold, make_fine, make_loan, seed_catalogue

API = "/api/v1"


@pytest.fixture
def seeded(app, admin):
    return seed_catalogue(app, admin)


@pytest.fixture
def people(create_user):
    return create_user("member"), create_user("member"), create_user("member")


@pytest.fixture
def desk(client, librarian, headers_for):
    return headers_for(librarian)


@pytest.fixture
def api(client, headers_for):
    class Api:
        def reserve(self, user, book_id):
            return client.post(
                f"{API}/reservations", json={"book_id": book_id}, headers=headers_for(user)
            )

        def cancel(self, user, reservation_id):
            return client.delete(f"{API}/reservations/{reservation_id}", headers=headers_for(user))

        def mine(self, user, query=""):
            return client.get(f"{API}/reservations{query}", headers=headers_for(user)).json()

    return Api()


def status_of(db_rows, reservation_id):
    return next(r.status for r in db_rows(Reservation) if r.id == reservation_id)


def copy_state(db_rows):
    return next(c.status for c in db_rows(Copy))


@pytest.fixture
def lent_out(app, admin, seeded):
    """The seeded copy is on loan to a stranger, so the book has nothing available."""
    stranger = type("U", (), {"id": admin.id})()
    return make_loan(app, admin, stranger, seeded.barcode)


def give_back(client, desk, loan_id):
    response = client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    assert response.status_code == 200, response.text
    return response


# ------------------------------------------------------------- reserving


def test_reserving_a_book_on_the_shelf_holds_it_for_24_hours(api, people, seeded, db_rows):
    response = api.reserve(people[0], seeded.book_id)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "ready" and body["held_copy_barcode"] == seeded.barcode
    expires = datetime.fromisoformat(body["hold_expires_at"])
    assert timedelta(hours=23) < expires - datetime.now(UTC) <= timedelta(hours=24)
    assert copy_state(db_rows) == "on_hold"
    assert api.reserve(people[1], seeded.book_id).json()["status"] == "queued"


def test_librarian_confirms_by_issuing_the_held_copy(client, desk, api, people, seeded, db_rows):
    reservation = api.reserve(people[0], seeded.book_id).json()
    issued = client.post(
        f"{API}/loans",
        json={"user_id": people[0].id, "barcode": reservation["held_copy_barcode"]},
        headers=desk,
    )
    assert issued.status_code == 201
    assert status_of(db_rows, reservation["id"]) == "fulfilled"
    assert copy_state(db_rows) == "on_loan"


def test_uncollected_reservation_returns_to_the_catalogue(app, api, people, seeded, db_rows):
    reservation = api.reserve(people[0], seeded.book_id).json()
    expire_hold(app, reservation["id"])
    with app.state.db.write_session() as db:
        reservations.sweep_expired_holds(db, app.state.settings)
    assert status_of(db_rows, reservation["id"]) == "expired"
    assert copy_state(db_rows) == "available"


def test_reservations_and_loans_share_the_limit_of_5(app, admin, api, people):
    books = [
        seed_catalogue(app, admin, barcode=f"L{n}", isbn=f"978000000070{n}", title=f"T{n}")
        for n in range(6)
    ]
    for book in books[:5]:
        assert api.reserve(people[0], book.book_id).status_code == 201
    response = api.reserve(people[0], books[5].book_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "reservation_limit_reached"


def test_member_with_large_fines_cannot_reserve(app, admin, api, people, seeded):
    make_fine(app, admin, people[0], seeded.book_id, days_late=30)  # Rs 150
    response = api.reserve(people[0], seeded.book_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "fines_block_borrowing"


def test_reserving_when_nothing_is_available_joins_the_queue(api, people, seeded, lent_out):
    first = api.reserve(people[0], seeded.book_id)
    second = api.reserve(people[1], seeded.book_id)
    assert first.status_code == second.status_code == 201
    assert first.json()["status"] == "queued" and first.json()["queue_position"] == 1
    assert second.json()["queue_position"] == 2
    assert first.json()["book"]["title"] == "Seed Book"


def test_only_one_active_reservation_per_member_per_book(api, people, seeded, lent_out):
    first = api.reserve(people[0], seeded.book_id)
    again = api.reserve(people[0], seeded.book_id)
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_reserved"
    api.cancel(people[0], first.json()["id"])
    assert api.reserve(people[0], seeded.book_id).status_code == 201  # allowed after cancelling


def test_reserve_unknown_book_is_404_and_book_without_copies_is_reservable(
    api, people, seeded, app, admin
):
    assert api.reserve(people[0], 999).status_code == 404
    with app.state.db.write_session() as db:
        empty = catalogue.create_book(
            db, admin,
            BookCreate(
                isbn="9780000000999", title="No Copies Yet",
                category_id=seeded.category_id, author_ids=[seeded.author_id],
            ),
        )  # fmt: skip
    assert api.reserve(people[0], empty.id).status_code == 201


# ------------------------------------------- returning a copy with a queue


def test_return_holds_the_copy_for_the_first_in_line_for_24_hours(
    client, desk, api, people, seeded, lent_out, db_rows, audit_rows
):
    first = api.reserve(people[0], seeded.book_id).json()
    api.reserve(people[1], seeded.book_id)
    give_back(client, desk, lent_out)
    assert copy_state(db_rows) == "on_hold"
    mine = api.mine(people[0])["items"][0]
    assert mine["status"] == "ready" and mine["id"] == first["id"]
    assert mine["held_copy_barcode"] == seeded.barcode
    expires = datetime.fromisoformat(mine["hold_expires_at"])
    assert timedelta(hours=23) < expires - datetime.now(UTC) <= timedelta(hours=24)
    assert api.mine(people[1])["items"][0]["status"] == "queued"
    [returned] = audit_rows("loan.returned")
    assert returned.after["held_for_reservation_id"] == first["id"]
    assert len(audit_rows("reservation.ready")) == 1


def test_return_with_empty_queue_makes_the_copy_available(client, desk, seeded, lent_out, db_rows):
    give_back(client, desk, lent_out)
    assert copy_state(db_rows) == "available"


def test_queue_is_first_come_first_served(client, desk, api, people, seeded, lent_out, db_rows):
    ids = [api.reserve(p, seeded.book_id).json()["id"] for p in people]
    give_back(client, desk, lent_out)
    assert [status_of(db_rows, i) for i in ids] == ["ready", "queued", "queued"]
    api.cancel(people[0], ids[0])  # the first gives up: the copy goes to the SECOND person
    assert [status_of(db_rows, i) for i in ids] == ["cancelled", "ready", "queued"]
    assert copy_state(db_rows) == "on_hold"
    api.cancel(people[1], ids[1])
    assert [status_of(db_rows, i) for i in ids] == ["cancelled", "cancelled", "ready"]
    api.cancel(people[2], ids[2])  # nobody left: the copy becomes available again
    assert copy_state(db_rows) == "available"


# --------------------------------------- borrowing a held copy (change 5)


def test_held_copy_can_only_be_borrowed_by_the_member_it_is_held_for(
    client, desk, api, people, seeded, lent_out, db_rows
):
    holder, other, _ = people
    reservation_id = api.reserve(holder, seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)

    stranger = client.post(
        f"{API}/loans", json={"user_id": other.id, "barcode": seeded.barcode}, headers=desk
    )
    assert stranger.status_code == 409 and stranger.json()["error"]["code"] == "copy_on_hold"
    assert copy_state(db_rows) == "on_hold" and status_of(db_rows, reservation_id) == "ready"

    ok = client.post(
        f"{API}/loans", json={"user_id": holder.id, "barcode": seeded.barcode}, headers=desk
    )
    assert ok.status_code == 201
    assert copy_state(db_rows) == "on_loan"
    assert status_of(db_rows, reservation_id) == "fulfilled"  # same transaction as the loan


def test_borrowing_the_held_copy_marks_reservation_fulfilled_with_audit(
    client, desk, api, people, seeded, lent_out, audit_rows
):
    holder = people[0]
    api.reserve(holder, seeded.book_id)
    give_back(client, desk, lent_out)
    client.post(
        f"{API}/loans", json={"user_id": holder.id, "barcode": seeded.barcode}, headers=desk
    )
    [row] = audit_rows("reservation.fulfilled")
    assert row.before["status"] == "ready" and row.after["status"] == "fulfilled"


def test_failure_while_borrowing_a_held_copy_leaves_the_hold_untouched(
    app, client, desk, api, people, seeded, lent_out, db_rows, monkeypatch
):
    from app.services import audit

    holder = people[0]
    reservation_id = api.reserve(holder, seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)
    real = audit.record

    def failing(db, **kwargs):
        if kwargs["action"] == "loan.issued":
            raise RuntimeError("boom")
        return real(db, **kwargs)

    monkeypatch.setattr(audit, "record", failing)
    response = TestClient(app, raise_server_exceptions=False).post(
        f"{API}/loans", json={"user_id": holder.id, "barcode": seeded.barcode}, headers=desk
    )
    monkeypatch.undo()
    assert response.status_code == 500
    assert status_of(db_rows, reservation_id) == "ready"  # NOT fulfilled
    assert copy_state(db_rows) == "on_hold"
    assert len([loan for loan in db_rows(Loan) if loan.returned_at is None]) == 0


def test_borrowing_another_available_copy_fulfils_the_reservation_and_frees_the_held_one(
    app, admin, client, desk, api, people, seeded, lent_out, db_rows
):
    holder = people[0]
    reservation_id = api.reserve(holder, seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)  # copy 1 now held for holder
    with app.state.db.write_session() as db:  # copy 2 arrives... and is held? no: queue is
        # the holder's reservation is already 'ready', so nobody is queued: copy 2 is available
        second = catalogue.add_copy(db, app.state.settings, admin, seeded.book_id, "BC-0002")
    assert second.status == "available"
    ok = client.post(
        f"{API}/loans", json={"user_id": holder.id, "barcode": "BC-0002"}, headers=desk
    )
    assert ok.status_code == 201
    assert status_of(db_rows, reservation_id) == "fulfilled"
    assert {c.barcode: c.status for c in db_rows(Copy)} == {
        seeded.barcode: "available",  # the held copy was released
        "BC-0002": "on_loan",
    }


# ------------------------------------------------------- expired holds


def test_expired_hold_moves_to_the_next_person(
    app, client, desk, api, people, seeded, lent_out, db, db_rows, audit_rows
):
    first, second, _ = people
    id1 = api.reserve(first, seeded.book_id).json()["id"]
    id2 = api.reserve(second, seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)
    assert (status_of(db_rows, id1), status_of(db_rows, id2)) == ("ready", "queued")

    expire_hold(app, id1)  # the first person never came
    count = reservations.sweep_expired_holds(db, app.state.settings)

    assert count == 1
    assert (status_of(db_rows, id1), status_of(db_rows, id2)) == ("expired", "ready")
    assert copy_state(db_rows) == "on_hold"  # still held, now for the second person
    new_hold = next(r for r in db_rows(Reservation) if r.id == id2).hold_expires_at
    assert new_hold > utcnow() + timedelta(hours=23)  # a fresh 24 hours
    assert api.mine(second)["items"][0]["status"] == "ready"
    [expired_row] = audit_rows("reservation.expired")
    assert expired_row.actor_id is None  # done by the system


def test_expired_hold_with_nobody_waiting_frees_the_copy(
    app, client, desk, api, people, seeded, lent_out, db, db_rows
):
    id1 = api.reserve(people[0], seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)
    expire_hold(app, id1)
    reservations.sweep_expired_holds(db, app.state.settings)
    assert status_of(db_rows, id1) == "expired" and copy_state(db_rows) == "available"


def test_unexpired_holds_are_left_alone(app, client, desk, api, people, seeded, lent_out, db):
    api.reserve(people[0], seeded.book_id)
    give_back(client, desk, lent_out)
    assert reservations.sweep_expired_holds(db, app.state.settings) == 0


def test_next_person_can_borrow_as_soon_as_the_first_hold_has_expired(
    app, client, desk, api, people, seeded, lent_out, db_rows
):
    first, second, _ = people
    id1 = api.reserve(first, seeded.book_id).json()["id"]
    id2 = api.reserve(second, seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)
    expire_hold(app, id1)
    ok = client.post(
        f"{API}/loans", json={"user_id": second.id, "barcode": seeded.barcode}, headers=desk
    )
    assert ok.status_code == 201  # the lazy sweep inside borrow passed the hold on first
    assert (status_of(db_rows, id1), status_of(db_rows, id2)) == ("expired", "fulfilled")


def test_expired_holder_cannot_borrow_and_the_sweep_is_kept(
    app, client, desk, api, people, seeded, lent_out, db_rows
):
    first, second, _ = people
    id1 = api.reserve(first, seeded.book_id).json()["id"]
    id2 = api.reserve(second, seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)
    expire_hold(app, id1)
    late = client.post(
        f"{API}/loans", json={"user_id": first.id, "barcode": seeded.barcode}, headers=desk
    )
    assert late.status_code == 409 and late.json()["error"]["code"] == "copy_on_hold"
    assert (status_of(db_rows, id1), status_of(db_rows, id2)) == ("expired", "ready")


# --------------------------------------------------------------- cancel


def test_member_cancels_own_reservation_and_it_is_audited(
    api, people, seeded, lent_out, audit_rows
):
    rid = api.reserve(people[0], seeded.book_id).json()["id"]
    response = api.cancel(people[0], rid)
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert len(audit_rows("reservation.cancelled")) == 1
    again = api.cancel(people[0], rid)
    assert again.status_code == 409 and again.json()["error"]["code"] == "reservation_closed"


def test_member_cannot_cancel_or_see_someone_elses_reservation(
    api, people, seeded, lent_out, db_rows
):
    rid = api.reserve(people[0], seeded.book_id).json()["id"]
    assert api.cancel(people[1], rid).status_code == 404
    assert status_of(db_rows, rid) == "queued"
    assert api.mine(people[1])["total"] == 0
    assert api.mine(people[0])["total"] == 1


def test_member_cannot_list_another_members_reservations(client, api, people, headers_for):
    response = client.get(
        f"{API}/reservations?user_id={people[1].id}", headers=headers_for(people[0])
    )
    assert response.status_code == 403


def test_staff_can_cancel_and_filter(client, desk, api, people, seeded, lent_out):
    rid = api.reserve(people[0], seeded.book_id).json()["id"]
    listed = client.get(
        f"{API}/reservations?status=active&book_id={seeded.book_id}", headers=desk
    ).json()
    assert listed["total"] == 1
    assert client.delete(f"{API}/reservations/{rid}", headers=desk).status_code == 200
    assert client.get(f"{API}/reservations?status=cancelled", headers=desk).json()["total"] == 1
    assert client.get(f"{API}/reservations?status=bogus", headers=desk).status_code == 422


# ---------------------------------------- interaction with other rules


def test_renewal_is_refused_while_someone_is_waiting_for_the_book(
    client, desk, api, people, seeded, headers_for, app, admin
):
    borrower, waiter, _ = people
    loan_id = make_loan(app, admin, borrower, seeded.barcode)
    rid = api.reserve(waiter, seeded.book_id).json()["id"]
    refused = client.post(f"{API}/loans/{loan_id}/renew", headers=headers_for(borrower))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "reservation_waiting"
    api.cancel(waiter, rid)
    assert (
        client.post(f"{API}/loans/{loan_id}/renew", headers=headers_for(borrower)).status_code
        == 200
    )


def test_new_copy_or_restored_copy_goes_to_the_queue_first(
    client, desk, api, people, seeded, lent_out, app, db_rows
):
    rid = api.reserve(people[0], seeded.book_id).json()["id"]
    added = client.post(
        f"{API}/books/{seeded.book_id}/copies", json={"barcode": "NEW-77"}, headers=desk
    )
    assert added.json()["status"] == "on_hold"
    assert status_of(db_rows, rid) == "ready"


def test_deleting_a_book_that_only_has_a_reservation_is_409(
    api, people, client, desk, seeded, app, admin
):
    with app.state.db.write_session() as db:
        empty = catalogue.create_book(
            db, admin,
            BookCreate(
                isbn="9780000000998", title="Reserved Only",
                category_id=seeded.category_id, author_ids=[seeded.author_id],
            ),
        )  # fmt: skip
    api.reserve(people[0], empty.id)
    response = client.delete(f"{API}/books/{empty.id}", headers=desk)
    assert response.status_code == 409 and response.json()["error"]["code"] == "book_has_history"


def test_available_count_excludes_held_copies(
    client, desk, api, people, seeded, lent_out, headers_for, db_rows
):
    api.reserve(people[0], seeded.book_id)
    give_back(client, desk, lent_out)
    book = client.get(f"{API}/books/{seeded.book_id}", headers=desk).json()
    assert (book["total_copies"], book["available_copies"]) == (1, 0)


# ------------------------------------------------ database backstops


def _insert(db, book_id, user_id, status="queued", copy_id="NULL", expires="NULL"):
    db.execute(
        text(
            "INSERT INTO reservations "
            "(book_id, user_id, status, created_at, held_copy_id, hold_expires_at) "
            f"VALUES ({book_id}, {user_id}, '{status}', '2026-01-01', {copy_id}, {expires})"
        )
    )


def test_database_allows_only_one_active_reservation_per_member_per_book(app, seeded, member):
    with app.state.db.write_session() as db:
        _insert(db, seeded.book_id, member.id, status="cancelled")  # history may repeat
        _insert(db, seeded.book_id, member.id, status="expired")
        _insert(db, seeded.book_id, member.id)  # one active: fine
        with pytest.raises(IntegrityError, match="UNIQUE"):
            _insert(db, seeded.book_id, member.id, status="queued")
        db.rollback()


def test_database_requires_a_hold_for_ready_and_one_ready_per_copy(app, seeded, member, librarian):
    with app.state.db.write_session() as db:
        with pytest.raises(IntegrityError, match="ready_has_hold"):
            _insert(db, seeded.book_id, member.id, status="ready")
        db.rollback()
        _insert(db, seeded.book_id, member.id, "ready", seeded.copy_id, "'2026-02-01'")
        with pytest.raises(IntegrityError, match="UNIQUE"):
            _insert(db, seeded.book_id, librarian.id, "ready", seeded.copy_id, "'2026-02-01'")
        db.rollback()
        with pytest.raises(IntegrityError, match="status_valid"):
            _insert(db, seeded.book_id, librarian.id, status="waiting")
        db.rollback()


def test_every_reservation_change_is_in_the_audit_log(
    client, desk, api, people, seeded, lent_out, db_rows
):
    rid = api.reserve(people[0], seeded.book_id).json()["id"]
    give_back(client, desk, lent_out)
    client.post(
        f"{API}/loans", json={"user_id": people[0].id, "barcode": seeded.barcode}, headers=desk
    )
    actions = [r.action for r in db_rows(AuditLog) if r.entity_type == "reservation"]
    assert actions == ["reservation.created", "reservation.ready", "reservation.fulfilled"]
    assert rid  # used
    assert db_rows(Book)  # sanity
