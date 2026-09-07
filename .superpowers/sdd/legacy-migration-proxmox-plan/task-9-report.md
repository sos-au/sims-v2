# Task 9 report

## Scope

Standalone legacy certificate/document evidence migration and media copying. No Compose, deployment, proxy, DNS, TLS, startup or `simsctl` changes.

## Verification

Commands run from `apps/backend`:

- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_media.py`
  - Result: 4 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_sevadars.py::test_sevadars_import_card_qr_alias_language_and_contact_projections`
  - Result: 1 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run python -m compileall -q app/legacy_migration app/services/files.py tests/test_legacy_migration_media.py`
  - Result: passed with no output.
- `git diff --check`
  - Result: passed with no output.

The existing sevadar integration assertion now checks the complete media inventory: two sevadar photo references plus the required missing evidence reference.

Migration checks use disposable generated SQLite/media fixtures only. No production database or media was used.
