# Drop the event from sangat attendance

Status: Active
Owner: Lead developer
Approvers: Product, Centre Operations, QA
Date: 2026-08-11
Authority/spec: [Spec 07](../../product-specs/07-attendance-qr.md),
[Spec 10](../../product-specs/10-reports-exports.md)
Scope label: schema/migration
Approval evidence: User approved Plan 100 on 2026-08-11 and approved amending
Spec 07 in the same instruction. Spec 07 now states attendance is unique per
centre and date and records no event.
Feature branch: `feat/plan-100-drop-attendance-event`

## Purpose

A congregation headcount belongs to a centre and a date. The event adds a choice
operators do not make, and today the dropdown is always empty because no seeded
database has an event type matching the filter. Remove the event from the record
and from the screen.

## What changes

- One headcount per centre per day, instead of one per event per day.
- The `event_id` column goes. The event is no longer stored.
- The screen loses the event dropdown.
- The API stops accepting and returning the event.
- The CSV loses its `Event` column.

## Non-goals

- Fixing the `REGS` event type code. This plan removes the dependency; other code
  still uses the constant.
- Changing headcount fields or the legacy adult/child totalling rule.
- Event administration or the events screen.

## Progress

- [x] Product accepts losing the stored event, and Spec 07 amended to allow one
  entry per centre per day.
- [ ] Package 1 complete: database and model.
- [ ] Package 2 complete: API and contract.
- [ ] Package 3 complete: screen.
- [ ] Independent QA complete:
- [ ] Rerun complete:

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-11 | Drop `event_id` rather than keep it nullable. | The event is not part of this record. | The change is one way. Old rows lose which event they belonged to. |
| 2026-08-11 | Uniqueness becomes centre plus date. | That is what one headcount a day means. | A centre cannot hold two headcounts for one date. |
| 2026-08-11 | Stop the migration if duplicates exist. | Never delete attendance rows to fit a constraint. | Someone reconciles them first. Safe to run again after. |
| 2026-08-11 | Remove the `Event` column from the CSV. | The value no longer exists. | Export shape changes, so Spec 10 evidence needs re-approval. |

## Package 1: Database and model

New migration, next free number after the current head.

1. Count rows that share a centre and a date. If any exist, raise an error naming
   the count and stop before changing anything.
2. Drop the three triggers from `0051_sangat_attendance_centre`. One of them,
   `trg_event_centre_attendance_update`, sits on the `event` table — name it
   explicitly.
3. Rebuild the table: drop the foreign key to `event`, drop the index on
   `event_id`, drop `uq_sangat_attendance_event_date`, drop the `event_id` column,
   add `uq_sangat_attendance_centre_date` on `(centre_id, attendance_date)`.
4. Recreate the two `updated_at` triggers. The SQLite rebuild destroys them, and
   nothing fails loudly if they stay missing.

Then in `app/models/sangat_attendance.py`: delete `event_id` from the table class,
from `SangatAttendanceCreate`, and delete `event_id` and `event_name` from
`SangatAttendanceRecord`. Swap the unique constraint. Leave the two `REGS`
constants alone — `events.py` still imports them.

Downgrade recreates `event_id` as nullable and does not restore values. Say so in
the docstring.

## Package 2: API and contract

In `app/api/routes/sangat_attendance.py`:

- Create: delete the event lookup, `_validate_attendance_event`, and the check that
  `centre_id` matches the event centre. Authorise against `body.centre_id`. Look for
  duplicates by centre and date. The 409 message becomes "Attendance for this centre
  and date is already recorded".
- `_is_duplicate_date_conflict`: match the new constraint name.
- Update: authorise from `entry.centre_id` instead of fetching the event. Remove
  `event_id` from the audit before and after maps.
- Reads: remove the join to `event` and the `event_name` column.
- CSV: remove the `Event` header and its cell.
- Delete `_validate_attendance_event` and the `Event` and `EventType` imports.

Regenerate the contract:

```bash
uv run --project apps/backend --locked python scripts/verify_api_contract.py
cd apps/frontend && npm run contract:generate
```

## Package 3: Screen

In `apps/frontend/src/app/(app)/sangat-attendance/page.tsx`, remove the event
dropdown and its `Field`, `event_id` from `FormState`, `emptyForm` and
`recordToForm`, `defaultEventId`, `selectedEventId`, the `useSangatEvents` call, the
submit guard, the disabled button state, and the no-events message. Stop sending
`event_id`.

Remove `useSangatEvents` from `sangat-attendance-api.ts`. Delete
`sangat-attendance-events-api.ts` and its test once nothing imports them — grep first.

## Test cases

Write each one before the code it covers, and see it fail first.

### Backend — `app/tests/test_sangat_attendance_integrity.py`

| # | Test | Expected |
|---|---|---|
| 1 | Table shape after migration | `sangat_attendance` has no `event_id` column, no index on it and no foreign key to `event` |
| 2 | Unique rule | Two entries for the same centre and date are rejected; the second POST returns 409 with the centre-and-date message |
| 3 | Different centres, same date | Both entries are accepted |
| 4 | Same centre, different dates | Both entries are accepted |
| 5 | Create without an event | POST with `centre_id` and `attendance_date` only succeeds and returns 201 |
| 6 | Create rejects an event | POST including `event_id` is rejected as an unknown field |
| 7 | Response shape | The created record contains no `event_id` and no `event_name` |
| 8 | Centre isolation | A user scoped to centre A posting for centre B gets 403 |
| 9 | Update | PATCH changes counts and the date, and audit records the change without `event_id` |
| 10 | Update to a taken date | PATCH onto a date the centre already has returns 409, not a 500 |
| 11 | List | Entries with no event are returned, proving no join filters them out |
| 12 | CSV | The export has no `Event` column, and its remaining columns keep their order |

### Migration — `app/tests/test_schema_integrity.py`

| # | Test | Expected |
|---|---|---|
| 13 | Duplicate refusal | Two entries for one centre and date on the previous revision, then upgrade — raises an error naming the count, and the column still exists |
| 14 | Trigger survival | After upgrade, both `updated_at` triggers exist by name, and the three `0051` triggers are gone |
| 15 | Round trip | upgrade, downgrade, upgrade leaves the table with no `event_id` and the centre-date constraint present |
| 16 | Updated timestamp still works | Update a row after the migration and confirm `updated_at` changes |

### Frontend — `sangat-attendance/page.test.tsx`

| # | Test | Expected |
|---|---|---|
| 17 | No dropdown | The screen renders no Event control |
| 18 | Button always usable | The submit button is enabled with no events anywhere in the system |
| 19 | Submitted body | Recording sends `centre_id`, `attendance_date` and the counts, and no `event_id` |
| 20 | Duplicate message | A 409 from the API shows the backend message in the toast |
| 21 | Table | Recorded entries render with no event column |

## Validation

Run from `apps/backend/`:

```bash
uv run --locked --env-file .env.test pytest app/tests/test_sangat_attendance_integrity.py app/tests/test_schema_integrity.py -q
uv run --locked ruff check . && uv run --locked ruff format --check .
uv run --locked mypy app
uv run --locked --env-file .env.test pytest
uv run --locked python ../../scripts/verify_api_contract.py
```

Run from `apps/frontend/`:

```bash
npm run contract:check && npm run lint && npm run typecheck
npm test && npm run test:coverage && npm run format && npm run build
```

Then open `/sangat-attendance` at desktop and mobile width: record an entry, edit it,
try the same date twice, download the CSV.

## Recovery

Each package reverts by reverting its commit, but Packages 1 and 2 revert together —
once the column is gone the old API cannot be served. The migration changes no
headcount values and stops rather than deleting when duplicates exist.
