# PROGRESS

Read this first when continuing in a new session.

## Done
- Phase 1: setup, settings, DB events (BEGIN IMMEDIATE for writes), migrations, health, Ruff, pytest, CI
- Phase 2: auth, JWT, roles, users admin, member lookup, audit log, create_admin CLI

- Phase 3: authors, categories, books, copies, barcode lookup, delete-409, audit coverage test
- Phase 4: loans (borrow/return/renew), partial unique index, concurrency tests (2 and 10 simultaneous)
- Phase 5: fines (created only when late), part payments, overpayment 409, admin waive-all, borrow block > Rs 100, DB triggers, forced-failure return test

## Left
- Phases 6-11 (reservations, search, email, analytics, frontend, docker/readme)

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
