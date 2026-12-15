# PROGRESS

Read this first when continuing in a new session.

## Done
- Phase 1: setup, settings, DB events (BEGIN IMMEDIATE for writes), migrations, health, Ruff, pytest, CI
- Phase 2: auth, JWT, roles, users admin, member lookup, audit log, create_admin CLI

## Left
- Phases 3-11 (catalogue, loans, fines, reservations, search, email, analytics, frontend, docker/readme)

## Known problems / limits
- Docker is not installed on the dev machine, so Compose is not run locally (CI job builds it).

## Defaults chosen (not asked)
- Git identity for this repo: harishhh-paaatel (noreply email), set per-repo.
- Member lookup requires q >= 2 chars; barcode lookup arrives with copies (phase 3).
