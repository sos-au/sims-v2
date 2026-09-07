# Task 9 report

## Scope

Standalone legacy certificate/document evidence migration and bounded media copying. No Compose, deployment, proxy, DNS, TLS, startup or `simsctl` changes.

## Verification

Commands run from `apps/backend`:

- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_media.py`
  - Result: 3 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_sevadars.py::test_sevadars_import_card_qr_alias_language_and_contact_projections`
  - Result: 1 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_people.py`
  - Result: 8 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run python -m compileall -q app/legacy_migration app/services/files.py tests/test_legacy_migration_media.py`
  - Result: passed with no output.
- `git diff --check`
  - Result: passed with no output.

The migration integration tests use disposable generated SQLite/media fixtures only. No production database or media was used.
