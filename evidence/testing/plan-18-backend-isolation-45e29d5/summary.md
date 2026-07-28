# Plan 18 Package 2 Backend Isolation Evidence

Target SHA: `45e29d58bc1b46cf46b26eec9ebf50f1a7af67ef` (main before branch)
Branch: `test/plan-18-backend-isolation`
Date: 2026-07-29

## Scope

- Backend pytest marker taxonomy and strict marker configuration.
- Unit/authorisation-unit classification for existing in-memory tests.
- Migrated disposable SQLite fixtures for real-cookie integration tests.
- Fixture-level tests for Alembic migration and SQLite foreign-key enforcement.

## First Red

- Command: `uv run --locked --env-file .env.test pytest --strict-config --strict-markers -m integration`
- Baseline result before changes: no integration tests selected; current tests were unclassified and still used in-memory `SQLModel.metadata.create_all`.

## Verification

- `uv run --locked --env-file .env.test pytest --strict-config --strict-markers -m unit`: PASS, 18 passed.
- `uv run --locked --env-file .env.test pytest --strict-config --strict-markers -m integration`: PASS, 21 passed.
- `uv run --locked --env-file .env.test pytest --strict-config --strict-markers`: PASS, 39 passed.
- `uv run --locked ruff check .`: PASS.
- `uv run --locked ruff format --check .`: PASS.
- `python scripts/validate_docs.py docs`: PASS.

## Residual Warnings

Existing warnings remain visible in pytest output and are not suppressed:

- `datetime.utcnow()` deprecations in current auth/model/runtime code and one test.
- Alembic `path_separator` deprecation.
- Starlette `TestClient` `httpx` deprecation.

Fixing these touches runtime/dependency scope outside Package 2 and remains a follow-up
for owning packages.
