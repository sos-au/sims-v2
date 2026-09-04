# Scope-correction report

## Changes

- Added a frozen-runtime regression in `apps/backend/app/tests/test_run_backend.py`.
- Removed the frozen-startup legacy import and migration block from `apps/backend/run_backend.py`.
- Removed the now-unused `packaged_root()` helper from the startup module.
- Removed `migrate_legacy_data()` from `apps/backend/desktop_backup.py`.
- Removed the dedicated legacy-layout backup test and import.
- Kept normal `run_migrations()` execution and the `--migrate` maintenance command.
- Kept the verified desktop backup and restore functions unchanged.

## TDD evidence

Red run, before the production change:

```text
$ uv run pytest app/tests/test_run_backend.py -q -k frozen_startup_does_not_migrate_legacy_data
F                                                                        [100%]
E       AssertionError: assert [(PosixPath(...))] == []
```

The failure showed that frozen `start_runtime()` called the patched legacy migration function.

Green regression run:

```text
$ uv run pytest app/tests/test_run_backend.py -q -k frozen_startup_does_not_migrate_legacy_data
.                                                                        [100%]
```

## Focused verification

```text
$ uv run pytest app/tests/test_run_backend.py app/tests/test_desktop_backup.py -q
...........                                                              [100%]

$ uv run pytest app/tests/test_run_backend.py app/tests/test_desktop_paths.py app/tests/test_desktop_backup.py -q
...............                                                          [100%]
```

A repository search for `migrate_legacy_data` returned only the regression test's guard. No application or runtime source callsite remains. The startup regression also records that normal `run_migrations()` still runs during frozen startup. No container, Compose, network, DNS, VM, or customer data path was used.
