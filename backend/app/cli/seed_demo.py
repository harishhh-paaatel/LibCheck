"""Fill an EMPTY database with clearly fictional demo data.

    python -m app.cli.seed_demo

All demo accounts use @example.com (a domain reserved for examples). They share one password:
LIBCHECK_DEMO_PASSWORD if set, otherwise a random one that is printed once. Nothing is
hard-coded. It refuses to run in production or on a database that already has books.

Everything goes through the same service functions the API uses, so the business rules hold
and the audit log is filled. Past loans are made by passing an earlier `now`.
"""

import os
import secrets
import sys
from datetime import timedelta

from sqlalchemy import func, select

from app.db import Database
from app.models.base import utcnow
from app.models.catalogue import Book
from app.schemas.catalogue import BookCreate
from app.services import auth, catalogue, fines, loans, reservations, users
from app.settings import MIN_PASSWORD_LENGTH, Settings, get_settings

# Invented titles and authors. The ISBNs are made-up numbers for the demo only.
BOOKS = [
    ("The Lantern of Mirebrook", "Tessa Quillon", "Fiction", 2),
    ("Salt and Starlight", "Tessa Quillon", "Fiction", 1),
    ("A Field Guide to Paper Dragons", "Orrin Vale", "Fiction", 1),
    ("Practical Python for Tinkerers", "Meera Kallis", "Computing", 3),
    ("Databases Without Tears", "Meera Kallis", "Computing", 2),
    ("Networks from the Ground Up", "Devan Iyer", "Computing", 2),
    ("The Quiet Mathematics of Maps", "Lina Harrow", "Science", 2),
    ("Tides, Clouds and Other Machines", "Lina Harrow", "Science", 1),
    ("Small Kitchen, Big Flavours", "Anaya Brooke", "Cooking", 2),
    ("A History of Imaginary Cities", "Orrin Vale", "History", 1),
]
MEMBERS = [("Asha Demo", "asha"), ("Ravi Demo", "ravi"), ("Noor Demo", "noor")]


def seed(settings: Settings, database: Database, password: str) -> dict:
    now = utcnow()

    def session():
        return database.write_session()

    with database.read_session() as db:
        if db.scalar(select(func.count(Book.id))):
            raise RuntimeError("The database already has books; demo data needs an empty one.")

    with session() as db:
        admin = users.create_admin(db, "admin@example.com", "Admin Demo", password)
    with session() as db:
        librarian = auth.register_member(db, "librarian@example.com", "Libby Demo", password)
    with session() as db:
        librarian = users.set_role(db, admin, librarian.id, "librarian")
    members = []
    for name, handle in MEMBERS:
        with session() as db:
            members.append(auth.register_member(db, f"{handle}@example.com", name, password))

    categories, authors, books = {}, {}, {}
    for number, (title, author, category, copies) in enumerate(BOOKS, start=1):
        if category not in categories:
            with session() as db:
                categories[category] = catalogue.create_category(db, librarian, category).id
        if author not in authors:
            with session() as db:
                authors[author] = catalogue.create_author(db, librarian, author).id
        data = BookCreate(
            isbn=f"9780000001{number:03d}",
            title=title,
            category_id=categories[category],
            author_ids=[authors[author]],
            published_year=2000 + number,
            description="A made-up book for trying out LibCheck.",
        )
        with session() as db:
            books[title] = catalogue.create_book(db, librarian, data).id
        for copy in range(1, copies + 1):
            with session() as db:
                catalogue.add_copy(db, settings, librarian, books[title], f"LC-{number:03d}-{copy}")

    asha, ravi, noor = members

    def borrow(member, barcode, days_ago):
        with session() as db:
            when = now - timedelta(days=days_ago)
            return loans.borrow(db, settings, librarian, member.id, barcode, now=when).id

    def give_back(loan_id, days_ago):
        with session() as db:
            loans.return_loan(db, settings, librarian, loan_id, now=now - timedelta(days=days_ago))

    # History: returned on time, returned late (fines), still out, overdue.
    give_back(borrow(ravi, "LC-004-1", 50), 40)
    give_back(borrow(noor, "LC-001-1", 35), 28)
    give_back(borrow(asha, "LC-007-1", 30), 12)  # 4 days late
    give_back(borrow(ravi, "LC-005-1", 24), 2)  # 8 days late
    borrow(asha, "LC-004-2", 20)  # overdue
    borrow(asha, "LC-001-2", 3)
    borrow(ravi, "LC-009-1", 13)  # due tomorrow
    borrow(noor, "LC-003-1", 1)  # the only copy: others must reserve it
    with session() as db:
        reservations.reserve(db, settings, asha, books["A Field Guide to Paper Dragons"])

    with database.read_session() as db:
        ravi_fine = fines.list_fines(db, ravi, 1, 10)[0][0].id
    with session() as db:
        fines.record_payment(db, librarian, ravi_fine, 1500)

    return {"books": len(books), "accounts": 2 + len(members)}


def main() -> int:
    settings = get_settings()
    if settings.env == "production":
        print("Refusing to create demo data in production.", file=sys.stderr)
        return 1
    password = os.environ.get("LIBCHECK_DEMO_PASSWORD") or None
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(9)
    elif len(password) < MIN_PASSWORD_LENGTH:
        print(f"LIBCHECK_DEMO_PASSWORD needs {MIN_PASSWORD_LENGTH}+ characters.", file=sys.stderr)
        return 1
    database = Database(settings.database_url, settings.sqlite_busy_timeout_ms)
    try:
        summary = seed(settings, database, password)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        database.dispose()
    print(f"Added {summary['books']} books and {summary['accounts']} accounts.")
    print("Accounts: admin@, librarian@, asha@, ravi@, noor@ (all @example.com)")
    print(f"Password: {password}" if generated else "Password: the one you set.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
