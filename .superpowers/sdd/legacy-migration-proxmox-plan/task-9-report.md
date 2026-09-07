# Task 9 report

## Scope

Standalone legacy certificate/document evidence migration and media copying. No Compose, deployment, proxy, DNS, TLS, startup or `simsctl` changes.

## Verification

Commands run from `apps/backend`:

- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_media.py`
  - Result: 3 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run python -m compileall -q app/legacy_migration app/services/files.py`
  - Result: passed with no output.
- `git diff --check`
  - Result: passed with no output.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_sevadars.py::test_sevadars_import_card_qr_alias_language_and_contact_projections`
  - Result: expected legacy assertion conflict: the updated complete media ledger includes the newly required missing evidence reference, while this pre-Task-9 test expects only the two sevadar photo database entries (`3 != 2`). Migration itself reaches `BLOCKED`, not `FAILED`.

Migration checks use disposable generated SQLite/media fixtures only. No production database or media was used.
