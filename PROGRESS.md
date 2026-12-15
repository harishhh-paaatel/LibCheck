# PROGRESS

Read this first when continuing in a new session.

## Done
- Phase 1: setup, settings, DB events (BEGIN IMMEDIATE for writes), migrations, health, Ruff, pytest, CI
- Phase 2: auth, JWT, roles, users admin, member lookup, audit log, create_admin CLI

- Phase 3: authors, categories, books, copies, barcode lookup, delete-409, audit coverage test

## Left
- Phases 4-11 (loans, fines, reservations, search, email, analytics, frontend, docker/readme)

## Known problems / limits
- Docker is not installed on the dev machine, so Compose is not run locally (CI job builds it).

## Defaults chosen (not asked)
- Git identity for this repo: harishhh-paaatel (noreply email), set per-repo.
- Member lookup requires q >= 2 chars; barcode lookup arrives with copies (phase 3).
- Catalogue reading (books, authors, categories) needs login; any role. Copy lists/barcode lookup are staff only.
- Book delete: reservations check is added in phase 6 (table does not exist yet).
- ISBN is format-checked (10/13 digits), not checksum-verified.
- available_copies/total_copies are SQL column_property subqueries (calculated, never stored).
