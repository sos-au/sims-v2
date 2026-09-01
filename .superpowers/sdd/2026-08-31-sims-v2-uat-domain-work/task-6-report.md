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

## Round-2 correction evidence

### TDD

RED:

```text
uv run pytest app/tests/test_person_deletion.py::test_preflight_audit_count_includes_owned_file_rows -q
FAILED: expected audit group count 1, got 0
```

GREEN:

```text
uv run pytest app/tests/test_person_deletion.py -q
6 passed
```

### Focused commands and results

```text
uv run pytest app/tests/test_person_deletion.py -q
6 passed

uv run pytest app/tests/test_id_card_paper_print.py -q
17 passed

uv run python -m py_compile app/services/person_deletion.py app/services/audit_append_only.py app/services/id_card_paper_print.py app/api/routes/person_deletion.py app/alembic/versions/0072_domain_integrity.py app/alembic/versions/0118_person_deletion.py
passed

git diff --check
passed
```

The combined `test_person_deletion.py test_route_authz.py` command remains non-green on existing Seva Area fixture `parent_centre_id` failures and one obsolete centre-create assertion. The unrelated `test_audit_append_only.py::test_append_only_triggers_are_installed` check also reports existing audit updated-at trigger fixture drift.

### Fix details

- Added commit-time `FOR UPDATE` locking for the subject, parent Sangat, linked Sevadars and safety rows before the final safety query and hard delete.
- Centralised the ownership-specific deletion scope. Preflight audit counts/details now use the same entity set as commit, refreshed after duplicate handoff creation.
- Replaced MySQL trigger drop/create windows with connection-local session flags. Migration trigger definitions enforce the flags while SQLite keeps its transaction-safe maintenance window.
- Scrubbed deleted Sevadar IDs from retained card-batch snapshots and explicitly set their hash to `NULL`; print-batch reuse now fails with a clear invalidation conflict instead of a false canonical hash match.
- Stored deletion subject type/ID and centre in the handoff metadata. Resolved handoffs require an exact subject match and a National Admin resolver; resolution rejects malformed or mismatched reviews while preserving the returned request ID, state and action.

### Self-review

- Checked Sevadar-only deletion does not add the retained Sangat, family or waitlist rows to the destructive audit/alias scope.
- Checked Sangat deletion still includes empty-family records and all linked review candidates, while shared family files stay retained when the family remains populated.
- Checked MySQL hard-delete code performs no trigger DDL inside the transaction. Audit and ID-card mutation flags are cleared in `finally` blocks.
- `uv run pytest app/tests/test_person_deletion.py app/tests/test_id_card_paper_print.py -q`: `23 passed`.
- `uv run pytest app/tests/test_audit_append_only.py app/tests/test_id_cards_register.py app/tests/test_operational_placement.py app/tests/test_seva_assignment_integrity.py -q`: failed on existing audit updated-at trigger fixture drift, Seva Area fixtures with missing `parent_centre_id`, and pre-existing SQLite trigger expectations; no deletion test failed.
- `uv run pytest app/tests/test_audit_append_only.py -q -k 'direct_sql or orm_and_bulk or insert_via_writer or converge_fails or trigger_disabled or manual_drop'`: `6 passed`.
- Checked preflight and commit both use the refreshed scope, and the new tests cover owned-file audit detail and card snapshot invalidation.

## Round-4 correction evidence

### TDD

RED:

```text
uv run pytest app/tests/test_person_deletion.py::test_post_0118_file_and_waitlist_callers_use_live_people app/tests/test_person_deletion.py::test_0118_restores_sqlite_domain_and_updated_at_triggers -q
2 failed
The file caller raised sqlite3.OperationalError: no such column: deleted_at.
The migration trigger check found the domain and person updated-at triggers absent.

uv run pytest app/tests/test_person_deletion.py::test_mysql_trigger_refresh_follows_person_deletion_migration -q
1 failed
ModuleNotFoundError: No module named app.alembic.versions.0119_person_delete_triggers
```

GREEN:

```text
uv run pytest app/tests/test_person_deletion.py::test_post_0118_file_and_waitlist_callers_use_live_people app/tests/test_person_deletion.py::test_0118_restores_sqlite_domain_and_updated_at_triggers app/tests/test_person_deletion.py::test_mysql_trigger_refresh_follows_person_deletion_migration -q
3 passed

uv run pytest app/tests/test_person_deletion.py -q
9 passed

uv run pytest app/tests/test_person_deletion.py::test_0118_migration_restores_sqlite_domain_and_updated_at_triggers -q
1 passed
```

### Fix details

- Removed all remaining Sangat and Sevadar `deleted_at` predicates from active
  file-photo and waitlist contact-preference queries. Child File and Waitlist
  soft-removal fields remain unchanged.
- Restored SQLite domain-scope and Sangat/Sevadar updated-at triggers after the
  0118 table rebuild.
- Added migration `0119_person_delete_triggers`, which refreshes deployed
  MySQL audit-log and ID-card-event append-only triggers so their connection
  session deletion flags are honoured by installations already stamped at
  0118. The migration changes trigger definitions only and performs no person
  data conversion.

### Self-review

- Checked active `files.py` and `waitlist.py` queries for person-level
  `deleted_at` references; remaining matches are File or WaitlistEntry child
  retention fields.
- Checked the 0118 SQLite migration path restores both centre/seva scope
  enforcement and updated-at authority before completion.
- Checked 0119 has an 0118 down-revision and is a no-person-data trigger-only
  upgrade path for existing MySQL installations.

## Round-5 correction evidence

### TDD

RED:

```text
uv run pytest app/tests/test_person_deletion.py -q -k '0119_repairs_sqlite_triggers or 0119_mysql_refresh_restores_domain'
2 failed
SQLite 0119 repair left the dropped domain and updated-at triggers absent.
MySQL trigger refresh did not restore the domain triggers.
```

GREEN:

```text
uv run pytest app/tests/test_person_deletion.py -q -k '0119_repairs_sqlite_triggers or 0119_mysql_refresh_restores_domain'
2 passed
```

### Focused commands and results

```text
uv run pytest app/tests/test_person_deletion.py -q
11 passed

uv run pytest app/tests/test_audit_append_only.py -q -k 'direct_sql or orm_and_bulk or insert_via_writer or converge_fails or trigger_disabled or manual_drop'
6 passed

uv run pytest app/tests/test_sangat_attendance_integrity.py::test_migration_round_trip_keeps_constraints_and_triggers app/tests/test_person_deletion.py::test_0118_migration_restores_sqlite_domain_and_updated_at_triggers app/tests/test_person_deletion.py::test_0119_repairs_sqlite_triggers_and_downgrade_preserves_them -q
3 passed
```

### Fix details

- Added SQLite repair to migration 0119 for databases already stamped at 0118,
  and kept the repair active during 0119 downgrade.
- Restored MySQL domain-scope and Sangat/Sevadar updated-at triggers in both
  the 0118 cutover and the 0119 deployed-trigger repair.
- Made the shared SQLite and MySQL trigger restoration idempotent so repeated
  migration repair and downgrade paths safely replace existing definitions.

### Self-review

- Confirmed 0119 repairs all six domain-scope triggers and all Sangat/Sevadar
  updated-at triggers on SQLite and MySQL.
- Confirmed 0118 still drops rebuild-sensitive triggers before schema changes,
  then restores domain, timestamp, audit and ID-card trigger definitions.
- Confirmed no person rows, allocation data or storage keys are changed by
  either trigger-only repair path.
