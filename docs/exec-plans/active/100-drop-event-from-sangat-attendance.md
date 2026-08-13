# Drop event from Sangat attendance

Status: Implemented on `fix/merge-sangat-attendance`
Scope: Sangat headcount schema, API, UI and legacy import

Sangat headcount is one aggregate record per centre and attendance date. It no
longer depends on an Event or an EventType.

## Changes

- Added migration `0094_sangat_attendance_drop_event`, after merged migrations
  `0092` and `0093`.
- Migration refuses centre/date duplicates before changing schema.
- Migration removes `event_id`, event foreign key/index and centre/event scope
  triggers, then adds `uq_sangat_attendance_centre_date`.
- Migration preserves SQLite update-timestamp triggers and supports downgrade
  with the original non-null `event_id`; removed event values cannot be recovered.
- API request and response contracts no longer contain event fields.
- CSV no longer contains an Event column.
- UI no longer loads or selects events.
- Legacy import maps historical attendance directly to `centre_id`, rejects
  ambiguous mappings and conflicting existing rows, and runs in one transaction.
- Event administration no longer blocks event-type changes because of Sangat
  attendance rows. Seva and demand protections remain.

## Verification

- Backend focused tests: 30 passed.
- Ruff check, Ruff format check and mypy: passed.
- Frontend contract check, TypeScript, unit tests and component tests: passed.
- Frontend ESLint: no errors; two warnings originate from generated coverage
  files.
- Frontend Prettier: passed.

## Review notes

This change must preserve current operational placement, hosted-guest,
temporary-subject, QR and Seva behaviour. The corrective branch is based on
current `origin/main`, and does not overwrite migrations `0090`, `0092` or
`0093`.
