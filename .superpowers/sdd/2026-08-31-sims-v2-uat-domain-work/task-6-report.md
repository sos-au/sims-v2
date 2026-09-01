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

- Existing `deleted_at` columns remain on Sangat and Sevadar tables for compatibility with current callers. New person deletion permanently removes the subject and linked rows after preflight and staged storage handling.
