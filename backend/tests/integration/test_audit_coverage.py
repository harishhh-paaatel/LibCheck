"""Every endpoint that changes data must write at least one audit row.

SCENARIOS maps each data-changing endpoint to a function that calls it successfully.
`test_every_changing_endpoint_has_a_scenario` walks the real OpenAPI document, so a new
POST/PATCH/PUT/DELETE endpoint in a later phase fails the build until it is added here.
"""

from types import SimpleNamespace

import pytest

from app.models.audit import AuditLog
from app.schemas.catalogue import BookCreate
from app.services import catalogue
from tests.factories import make_fine, make_loan, make_reservation, seed_catalogue

API = "/api/v1"

# Endpoints that change data only in special cases, with the reason and where it is tested.
EXEMPT = {
    ("POST", "/auth/login"): "audits only when the failure counter changes; see test_auth.py",
}


@pytest.fixture
def world(app, client, admin, librarian, member, headers_for):
    seeded = seed_catalogue(app, admin)
    return SimpleNamespace(
        client=client,
        app=app,
        admin=admin,
        librarian=librarian,
        member=member,
        seeded=seeded,
        h_admin=headers_for(admin),
        h_staff=headers_for(librarian),
        h_member=headers_for(member),
        headers_for=headers_for,
    )


def new_isbn_book(world, isbn="9780000000555"):
    with world.app.state.db.write_session() as db:
        return catalogue.create_book(
            db, world.admin,
            BookCreate(
                isbn=isbn, title="Scratch", category_id=world.seeded.category_id,
                author_ids=[world.seeded.author_id],
            ),
        )  # fmt: skip


def lend(world):
    """A fresh active loan of the seeded copy to the member."""
    return make_loan(world.app, world.admin, world.member, world.seeded.barcode)


def new_fine(world):
    return make_fine(world.app, world.admin, world.member, world.seeded.book_id)[1]


def lend_out_and_reserve(world, user):
    """Seeded copy on loan to someone else, then `user` reserves the book."""
    make_loan(world.app, world.admin, world.admin, world.seeded.barcode)
    return make_reservation(world.app, user, world.seeded.book_id)


SCENARIOS = {
    ("POST", "/auth/register"): lambda w: w.client.post(
        f"{API}/auth/register",
        json={"email": "audit.reg@example.com", "name": "Reg", "password": "a-good-password"},
    ),
    ("PATCH", "/users/{user_id}"): lambda w: w.client.patch(
        f"{API}/users/{w.member.id}", json={"name": "Renamed"}, headers=w.h_admin
    ),
    ("PATCH", "/users/{user_id}/role"): lambda w: w.client.patch(
        f"{API}/users/{w.member.id}/role", json={"role": "librarian"}, headers=w.h_admin
    ),
    ("PATCH", "/users/{user_id}/active"): lambda w: w.client.patch(
        f"{API}/users/{w.member.id}/active", json={"is_active": False}, headers=w.h_admin
    ),
    ("POST", "/authors"): lambda w: w.client.post(
        f"{API}/authors", json={"name": "Audit Author"}, headers=w.h_staff
    ),
    ("POST", "/categories"): lambda w: w.client.post(
        f"{API}/categories", json={"name": "Audit Category"}, headers=w.h_staff
    ),
    ("POST", "/books"): lambda w: w.client.post(
        f"{API}/books",
        json={
            "isbn": "9780000000777",
            "title": "Audited",
            "category_id": w.seeded.category_id,
            "author_ids": [w.seeded.author_id],
        },
        headers=w.h_staff,
    ),  # fmt: skip
    ("PATCH", "/books/{book_id}"): lambda w: w.client.patch(
        f"{API}/books/{w.seeded.book_id}", json={"title": "Changed"}, headers=w.h_staff
    ),
    ("DELETE", "/books/{book_id}"): lambda w: w.client.delete(
        f"{API}/books/{new_isbn_book(w).id}", headers=w.h_staff
    ),
    ("POST", "/books/{book_id}/copies"): lambda w: w.client.post(
        f"{API}/books/{w.seeded.book_id}/copies", json={"barcode": "AUD-1"}, headers=w.h_staff
    ),
    ("POST", "/loans"): lambda w: w.client.post(
        f"{API}/loans",
        json={"user_id": w.member.id, "barcode": w.seeded.barcode},
        headers=w.h_staff,
    ),
    ("POST", "/loans/{loan_id}/return"): lambda w: w.client.post(
        f"{API}/loans/{lend(w)}/return", headers=w.h_staff
    ),
    ("POST", "/loans/{loan_id}/renew"): lambda w: w.client.post(
        f"{API}/loans/{lend(w)}/renew", headers=w.h_member
    ),
    ("POST", "/fines/{fine_id}/payments"): lambda w: w.client.post(
        f"{API}/fines/{new_fine(w)}/payments", json={"amount_paise": 100}, headers=w.h_staff
    ),
    ("POST", "/fines/{fine_id}/waive"): lambda w: w.client.post(
        f"{API}/fines/{new_fine(w)}/waive", headers=w.h_admin
    ),
    ("POST", "/reservations"): lambda w: (
        make_loan(w.app, w.admin, w.admin, w.seeded.barcode),
        w.client.post(
            f"{API}/reservations", json={"book_id": w.seeded.book_id}, headers=w.h_member
        ),
    )[1],
    ("DELETE", "/reservations/{reservation_id}"): lambda w: w.client.delete(
        f"{API}/reservations/{lend_out_and_reserve(w, w.member)}", headers=w.h_member
    ),
    ("PATCH", "/copies/{copy_id}"): lambda w: w.client.patch(
        f"{API}/copies/{w.seeded.copy_id}", json={"status": "withdrawn"}, headers=w.h_staff
    ),
}


def audit_count(world) -> int:
    with world.app.state.db.read_session() as db:
        return db.query(AuditLog).count()


@pytest.mark.parametrize("key", sorted(SCENARIOS), ids=lambda k: f"{k[0]} {k[1]}")
def test_endpoint_writes_an_audit_row(world, key):
    before = audit_count(world)
    response = SCENARIOS[key](world)
    assert response.status_code in (200, 201, 204), response.text
    assert audit_count(world) > before


def test_every_changing_endpoint_has_a_scenario(app):
    changing = set()
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            if method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                changing.add((method.upper(), path.removeprefix(API)))
    assert changing - set(SCENARIOS) - set(EXEMPT) == set()
    assert set(SCENARIOS) <= changing
