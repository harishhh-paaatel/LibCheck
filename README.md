# LibCheck

A library management system: a REST API (FastAPI, SQLAlchemy 2, SQLite, Alembic) with a plain
HTML/CSS/JavaScript frontend. Members search the catalogue, reserve books and see their loans
and fines. Librarians confirm reservations, issue and return books and manage stock. Admins
manage accounts and read the audit log. A background worker sends email notifications and
releases books that were reserved but not collected.

This is a student project. All demo data is invented.

| Catalogue (member) | My loans (member) |
| --- | --- |
| ![Catalogue](docs/screenshots/catalogue.png) | ![My loans](docs/screenshots/my-loans.png) |
| **Librarian desk** | **Analytics** |
| ![Librarian desk](docs/screenshots/librarian-desk.png) | ![Analytics](docs/screenshots/analytics.png) |

## What it does

- **Accounts and roles:** member, librarian, admin. Argon2 password hashes, 30-minute tokens,
  lockout after 5 wrong passwords.
- **Catalogue and inventory:** books, authors, categories, physical copies with barcodes.
- **Circulation:** borrow (up to 5, for 14 days), renew (twice), return, fines (Rs 5 per day,
  at most Rs 500), payments and waivers, online reservations with a 24-hour collection window.
- **Search:** title, author, ISBN and category, ranked, with partial words and small typos.
- **Insights and notifications:** analytics, email reminders, audit log of every change.

- **Interface:** a responsive design with a sidebar, a book-cover catalogue and a readable
  audit log. The staff menu has the desk and management pages; "My loans", "My fines" and
  "My reservations" are for members.

All these numbers are in one file, [`backend/app/settings.py`](backend/app/settings.py).

## Reserving a book

1. A member opens a book and presses **Reserve this book**.
2. If a copy is on the shelf it is held for them at once. If every copy is out, they join a
   first-come, first-served queue and get the next copy that comes back.
3. When the member collects the book, the librarian presses **Confirm & issue** on the desk,
   which starts a 14-day loan.
4. If that does not happen within 24 hours, the copy goes to the next person in the queue, or
   back to the catalogue. The worker does this, so keep it running.

A member's loans and reservations together cannot exceed 5, and a member who owes more than
Rs 100 cannot reserve.

## Run it (Docker)

```powershell
docker compose up --build
```

Then load the demo data. The command prints a random password for the demo accounts:

```powershell
docker compose exec api python -m app.cli.seed_demo
```

- App: http://localhost:8080
- API docs: http://localhost:8000/docs
- Emails (Mailpit inbox): http://localhost:8025

> The Docker setup is built and started by the GitHub Actions workflow. It was not run on the
> author's machine, which has no Docker.

## Run it (without Docker, Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\activate
cd backend
pip install -e ".[dev]"
alembic upgrade head
python -m app.cli.seed_demo
uvicorn --factory app.main:create_app --port 8000
```

In two more terminals (with the virtual environment active):

```powershell
python -m http.server 8080 --bind 127.0.0.1 --directory frontend
```

```powershell
cd backend
python -m app.cli.email_worker
```

Without Docker, emails are written as `.eml` files to `backend/sent_emails/`; nothing is sent.
To start with no demo data, create the first admin with
`python -m app.cli.create_admin --email you@example.com --name "Your Name"`.

Configuration comes from environment variables or a `.env` file (see `.env.example`). In
production (`LIBCHECK_ENV=production`) the app refuses to start without a strong
`LIBCHECK_JWT_SECRET`.

## Tests

```powershell
cd backend
ruff check . ; ruff format --check .
pytest -n auto --cov=app
```

The tests use real HTTP requests against a real, freshly migrated SQLite file. They include
simultaneous-borrow tests with threads, a forced failure in the middle of a return, a role
matrix over every endpoint and a check that every data-changing endpoint writes an audit row.
There are no browser tests for the frontend.

## Architecture

```mermaid
flowchart LR
  B[Browser<br/>HTML + ES modules] -- JSON over HTTP --> R
  subgraph API[FastAPI]
    R[routers<br/>HTTP only] --> S[services<br/>rules + transactions] --> M[SQLAlchemy models]
  end
  M --> D[(SQLite<br/>WAL mode)]
  W[email worker] --> S
  W -- SMTP or files --> E[Mailpit / folder]
```

## Database

```mermaid
erDiagram
  categories ||--o{ books : has
  books ||--o{ book_authors : ""
  authors ||--o{ book_authors : ""
  books ||--o{ copies : "physical copies"
  copies ||--o{ loans : ""
  users ||--o{ loans : borrows
  loans ||--o| fines : "only if late"
  users ||--o{ fines : owes
  fines ||--o{ fine_payments : ""
  books ||--o{ reservations : ""
  users ||--o{ reservations : ""
  copies |o--o{ reservations : "held for"
  users |o--o{ audit_logs : acts
```

Also: `email_outbox` (queued emails) and `books_fts` (the search index).

The database itself enforces the important rules: one active loan per copy, one active
reservation per member and book, payments plus waivers never above the fine, and audit rows
that cannot be updated or deleted.

Values that could drift are calculated, not stored: available copies, amount paid, amount owed
and queue position. A fine does not store who owes it; that is read through its loan.

The tables are in third normal form apart from these deliberate choices:

- `copies.status` is stored, although "on loan" and "on hold" could be derived from loans and
  reservations. It also records "withdrawn", and it makes availability cheap to read.
- `reservations.book_id` is needed while queuing; once a copy is held, the copy implies it.
- `audit_logs` and `email_outbox` keep snapshots (JSON values, the address used) on purpose,
  because history must not change when a record does.

## How a return works

One call to `POST /api/v1/loans/{id}/return` runs in **one** transaction opened with
`BEGIN IMMEDIATE`, so SQLite takes the write lock before anything is read:

1. Close the loan.
2. If it is late, create the fine.
3. If someone is waiting, hold the copy for the first in the queue for 24 hours; otherwise mark
   it available.
4. Queue the emails (rows in `email_outbox`).
5. Write the audit entries and commit.

If any of steps 1-3 or 5 fails, everything is rolled back. An email problem is the one
exception: queueing runs in a savepoint, so it can lose a notification but cannot stop a
return. Sending happens later in the worker.

## Design decisions and trade-offs

- **SQLite.** No server to run, one file, real transactions. It allows one writer at a time,
  which is fine for one library. Move to **PostgreSQL** for several API servers, heavy
  concurrent writing or a managed, replicated database; row locks (`SELECT ... FOR UPDATE`)
  would replace `BEGIN IMMEDIATE`, and the FTS5 search would need rewriting.
- **`BEGIN IMMEDIATE` only for writes.** Reads use a plain transaction with `query_only` on, so
  they never block each other and can never write by accident.
- **Role read from the database on every request**, so demoting or disabling someone works at
  once. The token carries only the user id and a version number.
- **Token in `sessionStorage`.** Simple and gone when the tab closes, but a script injected
  into the page could read it. The defences are text-only DOM rendering and a
  Content-Security-Policy. An `HttpOnly` cookie would hide the token but needs CSRF protection.
- **Outbox pattern** for email, so a mail server outage never affects the desk.
- **Money is integer paise; times are stored in UTC.**

## Known limits

- Anyone who knows an email address can lock that account for 15 minutes by guessing wrongly.
- Registration says when an email is already in use.
- There is no rate limiting apart from the account lockout.
- The login request takes the database write lock while it checks the password, so logins are
  handled one at a time.
- Typo-tolerant search compares against every title, which suits a small catalogue only.
- Email is "at least once": a crash between sending and recording could send one twice. Run
  only one worker.
- No password reset or email verification.
- A member can reserve again after a hold expires, so up to 5 copies can be kept off the shelf
  by someone who never collects them.
- Without the worker, an expired hold is only released when someone next reserves or borrows
  that title.
- The Docker setup is for development: plain HTTP, ports bound to `127.0.0.1`.

## Note on AI assistance

This project was built with substantial help from an AI coding assistant (Claude), which wrote
most of the code and tests to the author's specification.
