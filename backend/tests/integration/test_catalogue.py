import pytest

from app.models.catalogue import Book, Copy
from tests.factories import seed_catalogue

API = "/api/v1"


@pytest.fixture
def seeded(app, admin):
    return seed_catalogue(app, admin)


def book_body(seeded, **overrides):
    body = {
        "isbn": "978-0-14-312854-0",
        "title": "A New Book",
        "description": "About things.",
        "published_year": 2020,
        "category_id": seeded.category_id,
        "author_ids": [seeded.author_id],
    }
    body.update(overrides)
    return body


# ------------------------------------------------------------------ books


def test_librarian_creates_a_book_and_isbn_is_normalised(client, librarian, seeded, headers_for):
    response = client.post(f"{API}/books", json=book_body(seeded), headers=headers_for(librarian))
    assert response.status_code == 201
    body = response.json()
    assert body["isbn"] == "9780143128540"
    assert body["authors"][0]["id"] == seeded.author_id
    assert body["category"]["id"] == seeded.category_id
    assert body["total_copies"] == 0 and body["available_copies"] == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"isbn": "123"},
        {"isbn": "97801431285400000"},
        {"title": "  "},
        {"published_year": 999},
        {"author_ids": []},
        {"extra_field": 1},
    ],
)
def test_book_validation(client, librarian, seeded, headers_for, overrides):
    response = client.post(
        f"{API}/books", json=book_body(seeded, **overrides), headers=headers_for(librarian)
    )
    assert response.status_code == 422


def test_duplicate_isbn_is_409(client, librarian, seeded, headers_for):
    headers = headers_for(librarian)
    first = client.post(f"{API}/books", json=book_body(seeded), headers=headers)
    second = client.post(f"{API}/books", json=book_body(seeded, title="Other"), headers=headers)
    assert first.status_code == 201 and second.status_code == 409
    assert second.json()["error"]["code"] == "isbn_exists"


def test_unknown_category_or_author_is_404(client, librarian, seeded, headers_for):
    headers = headers_for(librarian)
    bad_cat = client.post(f"{API}/books", json=book_body(seeded, category_id=999), headers=headers)
    bad_author = client.post(
        f"{API}/books", json=book_body(seeded, author_ids=[999]), headers=headers
    )
    assert bad_cat.status_code == 404 and bad_author.status_code == 404


def test_member_can_read_but_not_write(client, member, seeded, headers_for):
    headers = headers_for(member)
    assert client.get(f"{API}/books/{seeded.book_id}", headers=headers).status_code == 200
    assert client.post(f"{API}/books", json=book_body(seeded), headers=headers).status_code == 403


def test_availability_is_calculated_from_copies(client, librarian, seeded, headers_for, app):
    headers = headers_for(librarian)
    book = client.get(f"{API}/books/{seeded.book_id}", headers=headers).json()
    assert (book["total_copies"], book["available_copies"]) == (1, 1)
    client.post(
        f"{API}/books/{seeded.book_id}/copies", json={"barcode": "BC-0002"}, headers=headers
    )
    client.patch(f"{API}/copies/{seeded.copy_id}", json={"status": "withdrawn"}, headers=headers)
    book = client.get(f"{API}/books/{seeded.book_id}", headers=headers).json()
    assert (book["total_copies"], book["available_copies"]) == (1, 1)  # 1 withdrawn, 1 new
    with app.state.db.write_session() as db:  # simulate the second copy being lent
        db.query(Copy).filter(Copy.barcode == "BC-0002").update({"status": "on_loan"})
        db.commit()
    book = client.get(f"{API}/books/{seeded.book_id}", headers=headers).json()
    assert (book["total_copies"], book["available_copies"]) == (1, 0)


def test_list_filters_and_pagination(client, member, admin, app, seeded, headers_for):
    other = seed_catalogue(app, admin, barcode="BC-0100", isbn="9780000000100", title="Another")
    headers = headers_for(member)
    listed = client.get(f"{API}/books?page_size=1", headers=headers).json()
    assert listed["total"] == 2 and len(listed["items"]) == 1
    by_cat = client.get(f"{API}/books?category_id={other.category_id}", headers=headers).json()
    assert [b["title"] for b in by_cat["items"]] == ["Another"]
    by_author = client.get(f"{API}/books?author_id={seeded.author_id}", headers=headers).json()
    assert [b["title"] for b in by_author["items"]] == ["Seed Book"]
    assert client.get(f"{API}/books?available=false", headers=headers).json()["total"] == 0
    assert client.get(f"{API}/books?available=true", headers=headers).json()["total"] == 2
    assert client.get(f"{API}/books?page_size=101", headers=headers).status_code == 422


def test_update_book_changes_authors_and_audits(
    client, librarian, seeded, headers_for, audit_rows, app, admin
):
    from app.services import catalogue

    with app.state.db.write_session() as db:
        second = catalogue.create_author(db, admin, "Second Author")
    response = client.patch(
        f"{API}/books/{seeded.book_id}",
        json={"title": "Better Title", "author_ids": [seeded.author_id, second.id]},
        headers=headers_for(librarian),
    )
    assert response.status_code == 200
    assert len(response.json()["authors"]) == 2
    [row] = audit_rows("book.updated")
    assert row.before["title"] == "Seed Book" and row.after["title"] == "Better Title"
    assert len(row.after["author_ids"]) == 2


def test_update_with_nothing_is_422_and_missing_book_is_404(client, librarian, seeded, headers_for):
    headers = headers_for(librarian)
    assert (
        client.patch(f"{API}/books/{seeded.book_id}", json={}, headers=headers).status_code == 422
    )
    assert client.patch(f"{API}/books/999", json={"title": "x"}, headers=headers).status_code == 404


# ----------------------------------------- delete: 409 when there is history


def test_delete_book_with_copies_is_409_and_nothing_is_lost(
    client, librarian, seeded, headers_for, db_rows
):
    response = client.delete(f"{API}/books/{seeded.book_id}", headers=headers_for(librarian))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "book_has_history"
    assert len(db_rows(Book)) == 1 and len(db_rows(Copy)) == 1


def test_delete_book_with_only_withdrawn_copies_is_still_409(
    client, librarian, seeded, headers_for
):
    headers = headers_for(librarian)
    client.patch(f"{API}/copies/{seeded.copy_id}", json={"status": "withdrawn"}, headers=headers)
    assert client.delete(f"{API}/books/{seeded.book_id}", headers=headers).status_code == 409


def test_delete_book_without_history_works_and_is_audited(
    client, librarian, seeded, headers_for, db_rows, audit_rows
):
    headers = headers_for(librarian)
    new = client.post(f"{API}/books", json=book_body(seeded), headers=headers).json()
    assert client.delete(f"{API}/books/{new['id']}", headers=headers).status_code == 204
    assert [b.id for b in db_rows(Book)] == [seeded.book_id]
    [row] = audit_rows("book.deleted")
    assert row.entity_id == new["id"] and row.before["title"] == "A New Book"
    assert client.delete(f"{API}/books/{new['id']}", headers=headers).status_code == 404


# ------------------------------------------------------------------ copies


def test_add_copy_and_duplicate_barcode(client, librarian, seeded, headers_for):
    headers = headers_for(librarian)
    ok = client.post(
        f"{API}/books/{seeded.book_id}/copies", json={"barcode": "NEW-1"}, headers=headers
    )
    dup = client.post(
        f"{API}/books/{seeded.book_id}/copies", json={"barcode": "NEW-1"}, headers=headers
    )
    assert ok.status_code == 201 and ok.json()["status"] == "available"
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "barcode_exists"
    bad = client.post(
        f"{API}/books/{seeded.book_id}/copies", json={"barcode": "no spaces!"}, headers=headers
    )
    assert bad.status_code == 422


def test_librarian_finds_copy_by_barcode(client, librarian, seeded, headers_for):
    response = client.get(
        f"{API}/copies/by-barcode/{seeded.barcode}", headers=headers_for(librarian)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == seeded.copy_id and body["book"]["title"] == "Seed Book"
    missing = client.get(f"{API}/copies/by-barcode/NOPE-1", headers=headers_for(librarian))
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "copy_not_found"


def test_old_copies_are_withdrawn_not_deleted_and_can_be_restored(
    client, librarian, seeded, headers_for, audit_rows
):
    headers = headers_for(librarian)
    gone = client.patch(
        f"{API}/copies/{seeded.copy_id}", json={"status": "withdrawn"}, headers=headers
    )
    assert gone.json()["status"] == "withdrawn"
    back = client.patch(
        f"{API}/copies/{seeded.copy_id}", json={"status": "available"}, headers=headers
    )
    assert back.json()["status"] == "available"
    assert len(audit_rows("copy.withdrawn")) == 1 and len(audit_rows("copy.restored")) == 1
    assert client.delete(f"{API}/copies/{seeded.copy_id}", headers=headers).status_code in (
        404,
        405,
    )


@pytest.mark.parametrize("busy", ["on_loan", "on_hold"])
def test_cannot_withdraw_a_copy_that_is_in_use(client, librarian, seeded, headers_for, app, busy):
    with app.state.db.write_session() as db:
        db.query(Copy).update({"status": busy})
        db.commit()
    response = client.patch(
        f"{API}/copies/{seeded.copy_id}",
        json={"status": "withdrawn"},
        headers=headers_for(librarian),
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "copy_in_use"


def test_staff_cannot_set_status_to_on_loan_by_hand(client, librarian, seeded, headers_for):
    response = client.patch(
        f"{API}/copies/{seeded.copy_id}", json={"status": "on_loan"}, headers=headers_for(librarian)
    )
    assert response.status_code == 422


# ------------------------------------------------ authors, categories


def test_authors_and_categories_unique_ignoring_case(client, librarian, headers_for):
    headers = headers_for(librarian)
    assert (
        client.post(f"{API}/authors", json={"name": "Jane Doe"}, headers=headers).status_code == 201
    )
    dup = client.post(f"{API}/authors", json={"name": "jane DOE"}, headers=headers)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "author_exists"
    assert (
        client.post(f"{API}/categories", json={"name": "Science"}, headers=headers).status_code
        == 201
    )
    dup = client.post(f"{API}/categories", json={"name": "SCIENCE"}, headers=headers)
    assert dup.status_code == 409
    names = [c["name"] for c in client.get(f"{API}/categories", headers=headers).json()]
    assert names == ["Science"]
    found = client.get(f"{API}/authors?q=jane", headers=headers).json()
    assert found["total"] == 1


# ------------------------------------------------ database-level rules


def test_database_refuses_invalid_copy_status_and_duplicate_barcode(app, seeded):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    with app.state.db.write_session() as db:
        with pytest.raises(IntegrityError, match="status_valid"):
            db.execute(text("UPDATE copies SET status = 'lost'"))
        db.rollback()
        with pytest.raises(IntegrityError, match="UNIQUE"):
            db.execute(
                text(
                    "INSERT INTO copies (barcode, book_id, status, created_at) "
                    f"VALUES ('{seeded.barcode}', {seeded.book_id}, 'available', '2026-01-01')"
                )
            )
        db.rollback()
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            db.execute(
                text(
                    "INSERT INTO copies (barcode, book_id, status, created_at) "
                    "VALUES ('ZZZ-9', 12345, 'available', '2026-01-01')"
                )
            )
        db.rollback()
