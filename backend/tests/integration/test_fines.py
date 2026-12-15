import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DatabaseError, IntegrityError
from starlette.testclient import TestClient

from app.models.audit import AuditLog
from app.models.catalogue import Copy
from app.models.fine import Fine, FinePayment
from app.models.loan import Loan
from app.services import fines as fine_service
from tests.factories import make_fine, make_loan, seed_catalogue
from tests.helpers import set_loan_times

API = "/api/v1"


@pytest.fixture
def seeded(app, admin):
    return seed_catalogue(app, admin)


@pytest.fixture
def desk(client, librarian, headers_for):
    return headers_for(librarian)


def late_return_via_api(client, app, desk, user, seeded, days_late):
    loan_id = make_loan(app, user, user, seeded.barcode)  # actor is irrelevant here
    set_loan_times(app, loan_id, due_in_days=-days_late, borrowed_days_ago=14 + days_late)
    return client.post(f"{API}/loans/{loan_id}/return", headers=desk)


# --------------------------------------------------- fine creation on return


def test_on_time_return_creates_no_fine_row(client, app, desk, member, seeded, db_rows):
    loan_id = make_loan(app, member, member, seeded.barcode)
    response = client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    assert response.status_code == 200 and response.json()["fine_paise"] == 0
    assert db_rows(Fine) == []


def test_return_exactly_on_the_due_time_creates_no_fine(app, admin, member, seeded, db):
    from app.services import loans

    loan = loans.borrow(db, app.state.settings, admin, member.id, seeded.barcode)
    loans.return_loan(db, app.state.settings, admin, loan.id, now=loan.due_at)
    assert db.scalars(select(Fine)).all() == []


def test_one_day_late_creates_a_5_rupee_fine(client, app, desk, member, seeded, audit_rows):
    response = late_return_via_api(client, app, desk, member, seeded, days_late=1)
    assert response.json()["fine_paise"] == 500
    [fine_row] = audit_rows("fine.created")
    assert fine_row.after["amount_paise"] == 500 and fine_row.after["owed_paise"] == 500
    [returned] = audit_rows("loan.returned")
    assert returned.after["fine_paise"] == 500


def test_fine_is_capped_at_500_rupees(client, app, desk, member, seeded, db_rows):
    late_return_via_api(client, app, desk, member, seeded, days_late=300)
    [fine] = db_rows(Fine)
    assert fine.amount_paise == 50_000


# ------------------------------------------------- forced failure mid-return


def test_error_in_the_middle_of_a_return_saves_nothing(
    client, app, desk, member, seeded, db_rows, audit_rows, monkeypatch
):
    """The fine row and the audit rows are written BEFORE the failure. They must vanish."""
    from app.services import audit

    loan_id = make_loan(app, member, member, seeded.barcode)
    set_loan_times(app, loan_id, due_in_days=-5, borrowed_days_ago=19)
    audit_before = len(audit_rows())
    real_record = audit.record

    def failing_record(db, **kwargs):
        if kwargs["action"] == "loan.returned":
            raise RuntimeError("simulated crash in the middle of the return")
        return real_record(db, **kwargs)

    monkeypatch.setattr(audit, "record", failing_record)
    safe_client = TestClient(app, raise_server_exceptions=False)
    response = safe_client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    monkeypatch.undo()

    assert response.status_code == 500
    assert db_rows(Fine) == []  # no fine
    assert len(audit_rows()) == audit_before  # no audit rows, including fine.created
    [loan] = db_rows(Loan)
    assert loan.returned_at is None  # loan still open
    assert next(c.status for c in db_rows(Copy)) == "on_loan"  # copy still on loan
    # and the system still works afterwards: the same return now succeeds
    assert client.post(f"{API}/loans/{loan_id}/return", headers=desk).status_code == 200


# ------------------------------------------------------------ privacy


def test_member_sees_only_own_fines(client, app, admin, member, create_user, seeded, headers_for):
    other = create_user("member")
    _, mine = make_fine(app, admin, member, seeded.book_id)
    _, theirs = make_fine(app, admin, other, seeded.book_id)
    h = headers_for(member)
    listed = client.get(f"{API}/fines", headers=h).json()
    assert [f["id"] for f in listed["items"]] == [mine]
    assert client.get(f"{API}/fines/{theirs}", headers=h).status_code == 404
    assert client.get(f"{API}/fines/{mine}", headers=h).status_code == 200
    assert client.get(f"{API}/fines?user_id={other.id}", headers=h).status_code == 403


def test_member_cannot_see_other_members_loans_or_fines_together(
    client, app, admin, member, create_user, seeded, headers_for
):
    other = create_user("member")
    loan_id, fine_id = make_fine(app, admin, other, seeded.book_id)
    h = headers_for(member)
    assert client.get(f"{API}/loans/{loan_id}", headers=h).status_code == 404
    assert client.get(f"{API}/fines/{fine_id}", headers=h).status_code == 404
    assert client.get(f"{API}/loans", headers=h).json()["total"] == 0
    assert client.get(f"{API}/fines", headers=h).json()["total"] == 0


def test_staff_can_list_and_filter_fines(client, app, admin, desk, member, seeded):
    _, open_fine = make_fine(app, admin, member, seeded.book_id)
    _, paid_fine = make_fine(app, admin, member, seeded.book_id, days_late=1)
    client.post(f"{API}/fines/{paid_fine}/payments", json={"amount_paise": 500}, headers=desk)
    assert client.get(f"{API}/fines?user_id={member.id}", headers=desk).json()["total"] == 2
    open_list = client.get(f"{API}/fines?status=open", headers=desk).json()
    assert [f["id"] for f in open_list["items"]] == [open_fine]
    assert client.get(f"{API}/fines?status=settled", headers=desk).json()["total"] == 1


# ------------------------------------------------------------- payments


def pay(client, desk, fine_id, amount):
    return client.post(
        f"{API}/fines/{fine_id}/payments", json={"amount_paise": amount}, headers=desk
    )


def test_fine_can_be_paid_in_parts(client, app, admin, desk, member, seeded, audit_rows):
    _, fine_id = make_fine(app, admin, member, seeded.book_id, days_late=4)  # Rs 20 = 2000
    first = pay(client, desk, fine_id, 500)
    assert first.status_code == 201
    assert (first.json()["paid_paise"], first.json()["owed_paise"]) == (500, 1500)
    second = pay(client, desk, fine_id, 1500)
    assert second.json()["owed_paise"] == 0 and len(second.json()["payments"]) == 2
    assert len(audit_rows("fine.payment_recorded")) == 2


def test_overpayment_is_rejected_and_nothing_is_saved(
    client, app, admin, desk, member, seeded, db_rows, audit_rows
):
    _, fine_id = make_fine(app, admin, member, seeded.book_id, days_late=2)  # 1000
    audit_before = len(audit_rows())
    response = pay(client, desk, fine_id, 1001)
    assert response.status_code == 409 and response.json()["error"]["code"] == "overpayment"
    assert db_rows(FinePayment) == [] and len(audit_rows()) == audit_before
    pay(client, desk, fine_id, 700)
    assert pay(client, desk, fine_id, 301).status_code == 409  # only 300 left
    assert pay(client, desk, fine_id, 300).status_code == 201
    assert pay(client, desk, fine_id, 1).status_code == 409  # fully paid


@pytest.mark.parametrize("amount", [0, -5, 1.5, "100", None])
def test_bad_payment_amounts_are_422(client, app, admin, desk, member, seeded, amount):
    _, fine_id = make_fine(app, admin, member, seeded.book_id)
    assert pay(client, desk, fine_id, amount).status_code == 422


def test_member_cannot_record_payments_and_unknown_fine_is_404(
    client, app, admin, member, seeded, headers_for, desk
):
    _, fine_id = make_fine(app, admin, member, seeded.book_id)
    assert pay(client, headers_for(member), fine_id, 100).status_code == 403
    assert pay(client, desk, 9999, 100).status_code == 404


# --------------------------------------------------------------- waiving


def test_only_admin_can_waive_and_it_waives_the_whole_balance(
    client, app, admin, desk, member, seeded, headers_for, audit_rows
):
    _, fine_id = make_fine(app, admin, member, seeded.book_id, days_late=4)  # 2000
    pay(client, desk, fine_id, 500)
    assert client.post(f"{API}/fines/{fine_id}/waive", headers=desk).status_code == 403
    waived = client.post(f"{API}/fines/{fine_id}/waive", headers=headers_for(admin))
    body = waived.json()
    assert waived.status_code == 200
    assert (body["waived_paise"], body["paid_paise"], body["owed_paise"]) == (1500, 500, 0)
    [row] = audit_rows("fine.waived")
    assert row.before["owed_paise"] == 1500 and row.after["owed_paise"] == 0


def test_waiving_and_paying_together_never_exceed_the_fine(
    client, app, admin, desk, member, seeded, headers_for
):
    _, fine_id = make_fine(app, admin, member, seeded.book_id, days_late=2)
    h_admin = headers_for(admin)
    assert client.post(f"{API}/fines/{fine_id}/waive", headers=h_admin).status_code == 200
    assert pay(client, desk, fine_id, 1).status_code == 409  # nothing left to pay
    again = client.post(f"{API}/fines/{fine_id}/waive", headers=h_admin)
    assert again.status_code == 409 and again.json()["error"]["code"] == "fine_settled"


# --------------------------------------------------- borrowing is blocked


def test_member_owing_more_than_100_rupees_cannot_borrow(client, app, admin, desk, member, seeded):
    make_fine(app, admin, member, seeded.book_id, days_late=21)  # Rs 105 = 10500
    response = client.post(
        f"{API}/loans", json={"user_id": member.id, "barcode": seeded.barcode}, headers=desk
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "fines_block_borrowing"


def test_owing_exactly_100_rupees_can_still_borrow(client, app, admin, desk, member, seeded):
    make_fine(app, admin, member, seeded.book_id, days_late=20)  # Rs 100 = 10000
    response = client.post(
        f"{API}/loans", json={"user_id": member.id, "barcode": seeded.barcode}, headers=desk
    )
    assert response.status_code == 201


def test_paying_down_below_the_limit_unblocks_borrowing(client, app, admin, desk, member, seeded):
    _, fine_id = make_fine(app, admin, member, seeded.book_id, days_late=21)
    body = {"user_id": member.id, "barcode": seeded.barcode}
    assert client.post(f"{API}/loans", json=body, headers=desk).status_code == 409
    pay(client, desk, fine_id, 500)  # now owes exactly Rs 100
    assert client.post(f"{API}/loans", json=body, headers=desk).status_code == 201


def test_total_owed_adds_up_across_fines(app, admin, member, seeded, db):
    make_fine(app, admin, member, seeded.book_id, days_late=2)  # 1000
    make_fine(app, admin, member, seeded.book_id, days_late=3)  # 1500
    assert fine_service.total_owed_paise(db, member.id) == 2500
    assert fine_service.total_owed_paise(db, member.id + 99) == 0


# ------------------------------------------------ database-level backstops


def test_database_checks_waived_cannot_exceed_amount(app, admin, member, seeded):
    loan_id, _ = make_fine(app, admin, member, seeded.book_id, days_late=2)
    insert = (
        "INSERT INTO fines (loan_id, user_id, amount_paise, waived_paise, created_at) "
        "VALUES ({loan}, {user}, {amount}, {waived}, '2026-01-01')"
    )
    with app.state.db.write_session() as db:
        db.execute(text("DELETE FROM fines"))  # free the loan_id for the raw inserts below
        with pytest.raises(IntegrityError, match="waived_within_amount"):
            db.execute(text(insert.format(loan=loan_id, user=member.id, amount=500, waived=501)))
        db.rollback()
        with pytest.raises(IntegrityError, match="amount_positive"):
            db.execute(text(insert.format(loan=loan_id, user=member.id, amount=0, waived=0)))
        db.rollback()
        with pytest.raises(IntegrityError, match="waived_non_negative"):
            db.execute(text(insert.format(loan=loan_id, user=member.id, amount=500, waived=-1)))
        db.rollback()


def test_database_refuses_payments_beyond_the_fine_even_with_raw_sql(app, admin, member, seeded):
    _, fine_id = make_fine(app, admin, member, seeded.book_id, days_late=2)  # 1000
    insert = (
        "INSERT INTO fine_payments (fine_id, amount_paise, paid_at, received_by_id) "
        f"VALUES ({fine_id}, {{amount}}, '2026-01-01', {admin.id})"
    )
    with app.state.db.write_session() as db:
        db.execute(text("UPDATE fines SET waived_paise = 400"))
        db.execute(text(insert.format(amount=600)))  # 400 waived + 600 paid = 1000: allowed
        with pytest.raises(DatabaseError, match="cannot exceed"):
            db.execute(text(insert.format(amount=1)))
        db.rollback()
    with app.state.db.write_session() as db:
        db.execute(text(insert.format(amount=900)))
        with pytest.raises(DatabaseError, match="cannot exceed"):
            db.execute(text("UPDATE fines SET waived_paise = 200"))  # 900 + 200 > 1000
        db.rollback()


def test_payments_cannot_be_changed_or_deleted(app, admin, desk, client, member, seeded):
    _, fine_id = make_fine(app, admin, member, seeded.book_id)
    pay(client, desk, fine_id, 100)
    with app.state.db.write_session() as db:
        with pytest.raises(DatabaseError, match="cannot be changed"):
            db.execute(text("UPDATE fine_payments SET amount_paise = 1"))
        db.rollback()
        with pytest.raises(DatabaseError, match="cannot be deleted"):
            db.execute(text("DELETE FROM fine_payments"))
        db.rollback()


def test_audit_rows_exist_for_fine_money_events(
    client, app, admin, desk, member, seeded, headers_for, db_rows
):
    _, fine_id = make_fine(app, admin, member, seeded.book_id)
    pay(client, desk, fine_id, 100)
    client.post(f"{API}/fines/{fine_id}/waive", headers=headers_for(admin))
    actions = {r.action for r in db_rows(AuditLog)}
    assert {"fine.created", "fine.payment_recorded", "fine.waived"} <= actions
