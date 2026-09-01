# Task 6 report

## Delivered

- Added scoped person deletion preflight, staged file moves, transactional hard deletion, purge retry, and privacy audit recording.
- Added centre-scoped `person.delete` permission and route authorisation for Centre Admin and National Admin.
- Added migration `0118_person_deletion` and durable deletion operation state.
- Added storage move support for local and Azure backends.
- Added deletion controls and confirmation dialog to Sangat and Sevadar profile pages.
- Added grouped-count deletion dialog test.

## TDD evidence

RED:

```text
uv run pytest app/tests/test_person_deletion.py -q
ModuleNotFoundError: No module named 'app.services.person_deletion'
```

GREEN:

```text
uv run pytest app/tests/test_person_deletion.py -q
2 passed
```

## Focused verification

- Backend deletion tests pass: `2 passed`.
- Python compile check passes for all new backend modules and migration.
- The requested frontend command runs the existing unit tests (`39 passed`) but the component Vitest process did not exit before the 120-second command limit. Direct component execution also did not exit before 45 seconds.
- The requested route authorisation set has existing failures unrelated to this change: centre hierarchy fixtures omit required `seva_area.parent_centre_id`, and one existing centre-create assertion expects obsolete behaviour. These failures occur before deletion routes execute.

## Notes

- The migration removes Sangat and Sevadar `deleted_at` columns; child operational rows retain their own history fields. New person deletion permanently removes the subject and linked rows after preflight and staged storage handling.

## Final verification

- `uv run pytest app/tests/test_person_deletion.py -q`: `3 passed` in a disposable migrated SQLite database. This covers an active-Seva Sangat blocker, linked active-Sevadar confirmation, Sevadar ownership retention, complete Sangat graph removal, and deletion-event privacy.
- `npm test -- --run src/components/person-delete-dialog.test.tsx`: frontend unit tests `39 passed`; the targeted component test `1 passed`.
- `npm run typecheck`: blocked by 20 existing diagnostics in unrelated rotation, Sangat, Seva Area and Sevadar-edit files. The changed deletion dialog and both profile pages have no syntax or missing-import diagnostics.
- The requested focused backend set ran against disposable migrated SQLite fixtures. Deletion tests passed. The command exited with 17 existing fixture failures before deletion routes ran: `parent_centre_id` is missing from older Seva Area fixtures, and one centre-create assertion expects obsolete payload behaviour.

## Self-review

- Confirmed the migration drops `sangat.deleted_at` and `sevadar.deleted_at`; the remaining active-code `deleted_at` references belong to child records (Seva, attendance, file or waitlist) or historical migrations.
- Confirmed staging persists only opaque destination keys, includes previously soft-removed files, restores moved objects on pre-commit failure, and propagates Azure purge/copy failures.
- Confirmed Sangat deletion stages only empty-family files, clears photo/file foreign keys, orders headshot derivative removal before masters, removes linked duplicate reviews and audit rows, and retains only grouped non-personal deletion event values.

## Concerns

- Full frontend typecheck remains blocked by unrelated existing contract/fixture diagnostics listed above.
- The requested backend focused command remains non-green for the unrelated Seva Area fixture failures listed above; the isolated deletion test file is green.

## Fix details

- Removed the last active person-path `sevadar.deleted_at` predicate.
- Added audit cleanup for empty-family files and retained family ownership behaviour for partial Sangat deletion graphs.
- Repaired migrated deletion tests to create real active Seva and ownership graphs, and to assert the no-personal-values event contract.
- Repaired the dialog test mock for controlled reasons and reset behaviour.

## Re-review follow-up verification

- `uv run python -m py_compile app/services/person_deletion.py app/api/routes/person_deletion.py app/storage/azure.py app/alembic/versions/0118_person_deletion.py`: passed.
- `uv run pytest app/tests/test_person_deletion.py -q`: `4 passed`, including durable staging failure and authorised retry.
- `npm test -- --run src/components/person-delete-dialog.test.tsx`: unit suite `39 passed`; targeted component test `1 passed`.
- Migrated obsolete person-deletion fixtures from removed `deleted_at` fields to explicit inactive or cancelled status. Family and seva report queries now exclude inactive Sangat rows.
- Re-review fixes include durable persisted duplicate handoffs, National Admin resolution attribution, request-scoped actor state, commit-time blocker revalidation, append-only audit and card-event maintenance windows, snapshot scrubbing, derivative-before-master file deletion, safe storage errors, and migration downgrade support.

## Follow-up self-review

- Confirmed `person_deletion.py` has no process-global actor or rollback state.
- Confirmed resolved duplicate handoffs require a National Admin in `updated_by` or `created_by`, and pending handoffs are reused.
- Confirmed staged operation keys contain no person identifier and staged operation rows survive failed restoration.

## Remaining concerns

- The broader requested backend command remains non-green on pre-existing Seva Area fixture `parent_centre_id` failures and one obsolete centre-create assertion; these occur outside the deletion tests.
- Full frontend typecheck remains blocked by unrelated existing diagnostics.
