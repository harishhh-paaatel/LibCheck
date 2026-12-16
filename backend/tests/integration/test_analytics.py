from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.services import analytics, catalogue
from tests.factories import make_fine, make_loan, seed_catalogue
from tests.helpers import set_loan_times

API = "/api/v1/analytics"


@pytest.fixture
def desk(librarian, headers_for):
    return headers_for(librarian)


@pytest.fixture
def seeded(app, admin):
    return seed_catalogue(app, admin)


def get(client, desk, path):
    response = client.get(f"{API}/{path}", headers=desk)
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_library_gives_zeros_not_errors(client, desk):
    assert get(client, desk, "top-books") == []
    assert get(client, desk, "category-usage") == []
    assert get(client, desk, "loan-status") == {"current": 0, "overdue": 0, "returned": 0}
    assert get(client, desk, "fines") == {
        "charged_paise": 0, "paid_paise": 0, "waived_paise": 0, "owed_paise": 0
    }  # fmt: skip
    weeks = get(client, desk, "loans-per-week?weeks=4")
    assert [w["loan_count"] for w in weeks] == [0, 0, 0, 0]


def test_top_books_counts_loans_per_title(client, desk, app, admin, member, seeded):
    other = seed_catalogue(app, admin, barcode="B2", isbn="9780000000200", title="Popular")
    make_fine(app, admin, member, other.book_id, days_late=0)
    make_fine(app, admin, member, other.book_id, days_late=0)
    make_loan(app, admin, member, seeded.barcode)
    top = get(client, desk, "top-books")
    assert [(b["title"], b["loan_count"]) for b in top] == [("Popular", 2), ("Seed Book", 1)]
    assert len(get(client, desk, "top-books?limit=1")) == 1


def test_current_and_overdue_loans(client, desk, app, admin, member, seeded):
    make_fine(app, admin, member, seeded.book_id, days_late=0)  # returned
    loan_id = make_loan(app, admin, member, seeded.barcode)
    assert get(client, desk, "loan-status") == {"current": 1, "overdue": 0, "returned": 1}
    set_loan_times(app, loan_id, due_in_days=-2, borrowed_days_ago=16)
    assert get(client, desk, "loan-status")["overdue"] == 1


def test_fines_charged_paid_waived_owed(client, desk, app, admin, member, seeded, headers_for):
    _, first = make_fine(app, admin, member, seeded.book_id, days_late=4)  # 2000
    _, second = make_fine(app, admin, member, seeded.book_id, days_late=2)  # 1000
    client.post(f"/api/v1/fines/{first}/payments", json={"amount_paise": 500}, headers=desk)
    client.post(f"/api/v1/fines/{second}/waive", headers=headers_for(admin))
    assert get(client, desk, "fines") == {
        "charged_paise": 3000, "paid_paise": 500, "waived_paise": 1000, "owed_paise": 1500
    }  # fmt: skip


def test_category_usage_includes_unused_categories(client, desk, app, admin, member, seeded, db):
    catalogue.create_category(db, admin, "Zoology")
    make_loan(app, admin, member, seeded.barcode)
    rows = get(client, desk, "category-usage")
    assert [(r["name"], r["book_count"], r["loan_count"]) for r in rows] == [
        ("Category 9780000000001", 1, 1),
        ("Zoology", 0, 0),
    ]


def test_loans_are_grouped_by_monday_based_weeks(app, admin, member, seeded):
    now = datetime(2026, 3, 18, 12, tzinfo=UTC)  # a Wednesday; its week starts 16 March
    for borrowed in ("2026-03-16 00:00:00", "2026-03-18 09:00:00", "2026-03-15 23:59:59",
                     "2026-01-01 10:00:00"):  # fmt: skip
        with app.state.db.write_session() as db:
            db.execute(
                text(
                    "INSERT INTO loans (copy_id, user_id, borrowed_at, due_at, returned_at, "
                    f"renewals_count) VALUES ({seeded.copy_id}, {member.id}, '{borrowed}', "
                    "'2027-01-01', '2026-04-01', 0)"
                )
            )
            db.commit()
    with app.state.db.read_session() as db:
        weeks = analytics.loans_per_week(db, 3, now=now)
    assert [(str(w["week_start"]), w["loan_count"]) for w in weeks] == [
        ("2026-03-02", 0),
        ("2026-03-09", 1),  # Sunday 15 March belongs to the week before
        ("2026-03-16", 2),
    ]
    # (the January loan is outside the three-week window, so it is not counted anywhere)


@pytest.mark.parametrize(
    "query",
    [
        "top-books?limit=0",
        "top-books?limit=101",
        "loans-per-week?weeks=0",
        "loans-per-week?weeks=53",
    ],
)
def test_bad_limits_are_422(client, desk, query):
    assert client.get(f"{API}/{query}", headers=desk).status_code == 422
