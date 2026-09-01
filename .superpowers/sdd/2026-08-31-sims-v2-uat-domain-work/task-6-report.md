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
