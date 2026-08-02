# Plan 12 Updated-at Integrity Evidence

Target SHA: `58c746227da30bd7d4d0441eed32eafcb99b3f3a`
Recorded: 2026-08-02
Disposition: Package 2 updated-at integrity SQLite slice PASS; Plan 12 remains active.

## First Red

`uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q`
failed because a direct database update left `updated_at` at its old value.

## Scope

- Add migration `0041_updated_at_integrity` after attendance provenance.
- Discover tables with shared `updated_at` columns and require one `id` primary key
  before creating triggers.
- Refresh unchanged `updated_at` values on direct SQLite writes.
- Generate equivalent MySQL triggers using UTC timestamps while preserving explicit
  caller-supplied timestamp values consistently with SQLite.
- Prove trigger removal and reapplication during migration rollback/recovery.
- Update migration-head isolation assertions to `0041_updated_at_integrity`.

## Verification

- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 122 tests, 61.57% coverage.
- `uv run --locked ruff check app`: PASS.
- `uv run --locked ruff format --check app`: PASS.
- `uv run --locked mypy app`: PASS.
- `npm test`: PASS, 3 test files, 5 tests.
- `npm run typecheck`: PASS.
- `npm run contract:check`: PASS.
- `npm run format`: PASS.
- `npm run lint`: PASS, 0 errors; two existing coverage-report warnings.
- `uv run --project apps/backend --locked python scripts/verify_api_contract.py`: PASS.
- `uv run --project apps/backend --locked python scripts/validate_docs.py docs`: PASS.

## Residual Risk

No live MySQL migration/runtime/restore profile is available in current Compose;
MySQL trigger execution remains unverified. Remaining Plan 12 work includes UTC
conversion for other domain instants, status/date/uniqueness constraints, cross-centre
reference integrity, reconciliation and independent QA.
