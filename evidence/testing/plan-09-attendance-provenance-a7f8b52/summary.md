# Plan 09 Attendance Provenance Evidence

Target SHA: `85ea2ef5c44d5878b29926818623776ce31e9449`
Recorded: 2026-08-02
Disposition: Package 1 provenance and UTC event foundation slice PASS; Plan 09 remains active.

## First Red

`uv run --locked --env-file .env.test pytest app/tests/test_attendance_provenance.py -q`
failed during collection because provenance types did not exist.

## Scope

- Add `CARD_SCAN`, `MANUAL_ENTRY` and `IMPORT` capture methods.
- Add `CONFIRMED`, `LIKELY` and `UNKNOWN` provenance confidence.
- Add recorded time, card reference, import-batch reference and bounded manual reason.
- Preserve historical source values while assigning all ambiguous legacy rows
  unconfirmed `IMPORT` provenance.
- Backfill centre-local legacy event times to UTC event fields and business-day keys.
- Make current attendance API writes use server-owned `MANUAL_ENTRY` provenance even
  when legacy `source=QR` input is supplied.
- Preserve existing attendance source compatibility and generated API contracts.
- Enforce provenance presence at the database boundary and refuse populated-data
  downgrade that would lose event metadata.

## Verification

- `uv run --locked --env-file .env.test pytest app/tests/test_attendance_provenance.py app/tests/test_attendance_day.py app/tests/test_attendance_queries.py -q`: PASS.
- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 120 tests, 61.42% coverage.
- `uv run --locked ruff check app`: PASS.
- `uv run --locked ruff format --check app`: PASS.
- `uv run --locked mypy app`: PASS.
- `uv run --project apps/backend --locked python scripts/verify_api_contract.py`: PASS.
- `npm run contract:check`: PASS.
- `npm run typecheck`: PASS.
- `npm test`: PASS, 3 test files, 5 tests.
- `npm run lint`: PASS, 0 errors; two existing coverage-report warnings.
- `npm run format`: PASS.
- `uv run --project apps/backend --locked python scripts/validate_docs.py docs`: PASS.

## Residual Risk

Retrospective windows, attendance-criteria selector/reporting, validated card/token
capture, immutable import staging, LAN HTTPS, backup/restore and Plan 12 cross-cutting
integrity remain open.
