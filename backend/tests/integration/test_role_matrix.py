"""Every role against every protected endpoint.

ROLE_MATRIX lists each protected endpoint and which roles may use it. A second test
walks the real OpenAPI document and FAILS if any secured endpoint is missing from the
matrix, so a new endpoint cannot be added in a later phase without being listed here.
"""

import pytest

from tests.factories import (
    make_empty_book,
    make_fine,
    make_loan,
    make_reservation,
    seed_catalogue,
)

API = "/api/v1"
ALL = ("member", "librarian", "admin")
STAFF = ("librarian", "admin")
ADMIN = ("admin",)

# (method, openapi path, allowed roles, url, json body)
ROLE_MATRIX = [
    ("GET", "/auth/me", ALL, "/auth/me", None),
    ("GET", "/users", ADMIN, "/users", None),
    ("GET", "/users/{user_id}", ADMIN, "/users/{other}", None),
    ("PATCH", "/users/{user_id}", ADMIN, "/users/{other}", {"name": "Someone Else"}),
    ("PATCH", "/users/{user_id}/role", ADMIN, "/users/{other}/role", {"role": "member"}),
    ("PATCH", "/users/{user_id}/active", ADMIN, "/users/{other}/active", {"is_active": True}),
    ("GET", "/members", STAFF, "/members?q=ab", None),
    ("GET", "/audit-logs", ADMIN, "/audit-logs", None),
    # catalogue
    ("GET", "/authors", ALL, "/authors", None),
    ("POST", "/authors", STAFF, "/authors", {"name": "Matrix Author"}),
    ("GET", "/categories", ALL, "/categories", None),
    ("POST", "/categories", STAFF, "/categories", {"name": "Matrix Category"}),
    ("GET", "/books", ALL, "/books", None),
    ("GET", "/books/{book_id}", ALL, "/books/{book}", None),
    ("POST", "/books", STAFF, "/books", "NEW_BOOK"),
    ("PATCH", "/books/{book_id}", STAFF, "/books/{book}", {"title": "Renamed"}),
    ("DELETE", "/books/{book_id}", STAFF, "/books/{book}", None),
    ("GET", "/books/{book_id}/copies", STAFF, "/books/{book}/copies", None),
    ("POST", "/books/{book_id}/copies", STAFF, "/books/{book}/copies", {"barcode": "MX-0001"}),
    ("GET", "/copies/by-barcode/{barcode}", STAFF, "/copies/by-barcode/{barcode}", None),
    ("PATCH", "/copies/{copy_id}", STAFF, "/copies/{copy}", {"status": "available"}),
    # circulation
    ("POST", "/loans", STAFF, "/loans", "NEW_LOAN"),
    ("GET", "/loans", ALL, "/loans", None),
    ("GET", "/loans/{loan_id}", ALL, "/loans/{loan}", None),
    ("POST", "/loans/{loan_id}/return", STAFF, "/loans/{loan}/return", None),
    ("POST", "/loans/{loan_id}/renew", ALL, "/loans/{loan}/renew", None),
    ("GET", "/fines", ALL, "/fines", None),
    ("GET", "/fines/{fine_id}", ALL, "/fines/{fine}", None),
    ("POST", "/fines/{fine_id}/payments", STAFF, "/fines/{fine}/payments", {"amount_paise": 100}),
    ("POST", "/fines/{fine_id}/waive", ADMIN, "/fines/{fine}/waive", None),
    ("POST", "/reservations", ALL, "/reservations", "NEW_RESERVATION"),
    ("GET", "/reservations", ALL, "/reservations", None),
    ("DELETE", "/reservations/{reservation_id}", ALL, "/reservations/{reservation}", None),
    ("GET", "/analytics/top-books", STAFF, "/analytics/top-books", None),
    ("GET", "/analytics/loans-per-week", STAFF, "/analytics/loans-per-week", None),
    ("GET", "/analytics/loan-status", STAFF, "/analytics/loan-status", None),
    ("GET", "/analytics/fines", STAFF, "/analytics/fines", None),
    ("GET", "/analytics/category-usage", STAFF, "/analytics/category-usage", None),
]

PUBLIC = {
    ("GET", "/health"),
    ("POST", "/auth/register"),
    ("POST", "/auth/login"),
}


@pytest.fixture
def people(app, create_user, headers_for):
    users = {role: create_user(role) for role in ALL}
    users["other"] = create_user("member")  # a target that is nobody's own account
    users["catalogue"] = seed_catalogue(app, users["admin"])
    _, users["fine_id"] = make_fine(app, users["admin"], users["other"], users["catalogue"].book_id)
    users["loan_id"] = make_loan(app, users["admin"], users["other"], users["catalogue"].barcode)
    empty_book = make_empty_book(app, users["admin"], users["catalogue"])  # nothing available
    users["reservation_id"] = make_reservation(app, users["other"], empty_book)
    return users, {role: headers_for(users[role]) for role in ALL}


@pytest.mark.parametrize("role", ["anonymous", *ALL])
@pytest.mark.parametrize(
    ("method", "path", "allowed", "url", "body"),
    ROLE_MATRIX,
    ids=[f"{m} {p}" for m, p, *_ in ROLE_MATRIX],
)
def test_role_against_endpoint(client, people, role, method, path, allowed, url, body):
    users, headers = people
    seeded = users["catalogue"]
    url = url.format(
        other=users["other"].id,
        book=seeded.book_id,
        copy=seeded.copy_id,
        barcode=seeded.barcode,
        loan=users["loan_id"],
        fine=users["fine_id"],
        reservation=users["reservation_id"],
    )
    url = f"{API}{url}"
    if body == "NEW_RESERVATION":
        body = {"book_id": seeded.book_id}
    if body == "NEW_LOAN":
        body = {"user_id": users["other"].id, "barcode": seeded.barcode}
    if body == "NEW_BOOK":
        body = {
            "isbn": "9780000000002", "title": "Matrix Book",
            "category_id": seeded.category_id, "author_ids": [seeded.author_id],
        }  # fmt: skip
    response = client.request(method, url, json=body, headers=headers.get(role, {}))
    if role == "anonymous":
        assert response.status_code == 401
    elif role in allowed:
        assert response.status_code not in (401, 403), response.text
    else:
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"


def test_every_secured_endpoint_is_in_the_matrix(app):
    in_matrix = {(method, path) for method, path, *_ in ROLE_MATRIX}
    missing = []
    for path, operations in app.openapi()["paths"].items():
        short = path.removeprefix(API)
        for method, operation in operations.items():
            key = (method.upper(), short)
            secured = bool(operation.get("security"))
            if secured and key not in in_matrix:
                missing.append(key)
            if not secured and key not in PUBLIC:
                missing.append(("NOT SECURED AND NOT LISTED PUBLIC", *key))
    assert missing == []


def test_public_endpoints_really_are_public(client):
    assert client.get(f"{API}/health").status_code == 200
