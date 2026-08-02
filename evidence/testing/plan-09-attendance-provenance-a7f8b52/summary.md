# Plan 09 Attendance Provenance Evidence

Target SHA: `a7f8b52ac463f3ba82c2fd4e6da25abe404835e4`
Recorded: 2026-08-02
Disposition: Package 1 provenance foundation slice PASS; Plan 09 remains active.

## First Red

`uv run --locked --env-file .env.test pytest app/tests/test_attendance_provenance.py -q`
failed during collection because provenance types did not exist.

## Scope

- Add `CARD_SCAN`, `MANUAL_ENTRY` and `IMPORT` capture methods.
- Add `CONFIRMED`, `LIKELY` and `UNKNOWN` provenance confidence.
- Add recorded time, card reference, import-batch reference and bounded manual reason.
- Backfill legacy `QR` rows as unconfirmed `CARD_SCAN` and legacy rows as unconfirmed
  `IMPORT`.
- Make current attendance API writes use server-owned `MANUAL_ENTRY` provenance even
  when legacy `source=QR` input is supplied.
- Preserve existing attendance source compatibility and generated API contracts.
- Prove forward migration and downgrade removal of provenance columns.

## Verification

- `uv run --locked --env-file .env.test pytest app/tests/test_attendance_provenance.py app/tests/test_attendance_day.py app/tests/test_attendance_queries.py -q`: PASS.
- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 120 tests, 61.25% coverage.
- `uv run --locked ruff check .`: PASS.
- `uv run --locked ruff format --check .`: PASS.
- `uv run --locked mypy app`: PASS.
- `uv run --project apps/backend python scripts/verify_api_contract.py`: PASS.
- `npm run contract:check`: PASS.
- `npm run typecheck`: PASS.
- `npm run format`: PASS.

## Residual Risk

Event-time UTC migration, retrospective windows, validated card/token capture,
immutable import staging, database-level provenance constraints and Plan 12
cross-cutting integrity remain open.
