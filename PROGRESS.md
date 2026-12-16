# PROGRESS

Read this first when continuing in a new session.

## Done
- Phase 1: setup, settings, DB events (BEGIN IMMEDIATE for writes), migrations, health, Ruff, pytest, CI
- Phase 2: auth, JWT, roles, users admin, member lookup, audit log, create_admin CLI

- Phase 3: authors, categories, books, copies, barcode lookup, delete-409, audit coverage test
- Phase 4: loans (borrow/return/renew), partial unique index, concurrency tests (2 and 10 simultaneous)
- Phase 5: fines (created only when late), part payments, overpayment 409, admin waive-all, borrow block > Rs 100, DB triggers, forced-failure return test
- Phase 6: reservations queue, 3-day holds, expiry sweep, held-copy borrow rules, book-delete 409 incl. reservations
- Phase 7: smart search (FTS5 ranked, prefix, filters, fuzzy fallback, hostile-input tests)
- Phase 8: email outbox, file/SMTP senders, worker (holds + reminders + send with 3 retries)
- Phase 9: analytics (top books, loans per week, loan status, fine totals, category use)
- Phase 10: frontend (plain ES modules): all screens; browser click-through still to do

- Phase 11: Dockerfiles, docker-compose, CI docker job, demo seed, README, screenshots
- Browser click-through as member, librarian, admin (desktop and phone width)

## Left
- Nothing from the phase plan. GitHub Actions (tests + Docker stack) passed on the Phase 11 commit.
## Known problems / limits
- Docker is not installed on the dev machine, so Compose is not run locally (CI job builds it).

## Defaults chosen (not asked)
- Git identity for this repo: harishhh-paaatel (noreply email), set per-repo.
- Member lookup requires q >= 2 chars; barcode lookup arrives with copies (phase 3).
- Catalogue reading (books, authors, categories) needs login; any role. Copy lists/barcode lookup are staff only.
- Book delete: reservations check is added in phase 6 (table does not exist yet).
- ISBN is format-checked (10/13 digits), not checksum-verified.
- available_copies/total_copies are SQL column_property subqueries (calculated, never stored).
- Loans can be issued to any active user (not only role member). Issue/return are staff-only; renew is owner or staff.
- A member asking for another member's loan gets 404 (not 403); asking list with user_id=other gets 403.
- Late days = whole 24h periods after due time (first 24h late is free). Renewal extends from the current due date by 14 days.
- Phase 4 return only closes loan + frees copy + audit; fine/hold/email steps are added in phases 5, 6, 8 inside the same transaction.
- Fine owed = amount - waived - sum(payments), calculated (column_property / SQL). Overpayment is 409 `overpayment`. Payments recorded by staff only (cash at desk).
- DB triggers (SQLite) block payments+waived > fine and any change/delete of fine_payments rows.
- Test suite takes ~100s locally (a fresh migrated SQLite per test).
- Run tests fast with: `pytest -n 4` (xdist). Whole suite ~35s that way, ~100s serial.
- Hold expiry is lazy (inside borrow/reserve for that book) plus `reservations.sweep_expired_holds` (the phase 8 worker will call it). Read endpoints never write; they show `hold_expired`.
- Reserving is allowed for any logged-in user (also staff); reservable even if a book has zero copies.
- A returned/added/restored copy is offered to the queue first via `reservations.release_copy` (single place that decides available vs on_hold).
- Search is GET /books?q=. FTS index books_fts is updated by services (create/update/delete book) in the same transaction; `search.rebuild_index` exists. Alembic ignores books_fts* tables (include_object).
- Fuzzy fallback = difflib over title+author words (threshold 0.75 in settings); loads all titles, so it is for small catalogues (known limit).
- Search needs login (any role).

- Email: LIBCHECK_EMAIL_BACKEND=file (default, writes .eml to LIBCHECK_EMAIL_DIR) or smtp (Compose -> Mailpit). Worker: `python -m app.cli.email_worker [--once]`; run one only (delivery is at-least-once).
- Overdue reminder is sent once per loan; due-soon once per loan per due date.
- A one-off 25-minute test run on day 1 did not reproduce (464 tests in 43s the next day).
- Analytics: staff only; weeks start Monday in UTC; 'most borrowed' is all time.
- Frontend: serve `frontend/` on http://localhost:8080; it calls the API on port 8000 of the same host. Hash routing, one index.html. Token in sessionStorage.

- Removed fines.user_id (3NF): edited the original fines migration because nothing is deployed. Delete any older local database and migrate again.
- 2026-12-17: members can reserve any book; a shelf copy is held 24h (hold_hours), librarian confirms by issuing it (desk "Confirm & issue"), else it returns to the catalogue (worker sweep). Loans + reservations capped at 5; fines over Rs 100 block reserving. Replaces the "no reserving while available" rule and the 3-day hold. My loans/fines/reservations pages are member-only.
